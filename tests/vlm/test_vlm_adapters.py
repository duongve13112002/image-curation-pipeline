"""Provider adapters: the request each one builds (mapping tables), the account of every profile field, and the
response parsers (including hostile input).

Class of the shapes under test: the OpenAI response layout with logprobs, the Anthropic response section, the Gemini
error body and `topCandidates` nesting are `assumption` rows (N127 to N129); the fields the notes mark `documented`
are the ones the tables below pin. A double is never live evidence."""

from __future__ import annotations

import base64
import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.vlm import ImageTransportUnsupported, MalformedResponse, VlmConfigError, VlmSettings
from curation.vlm.adapters import get_adapter
from curation.vlm.adapters.base import FIELDS, BuildInput, named_field
from curation.vlm.images import prepare_image
from doubles import STRUCTURED_OK, anthropic_reply, gemini_reply, openai_reply
from vlm_helpers import DictConfig, dict_config, image_bytes

_BASE: dict[tuple[str, str], dict[str, Any]] = {}
IMG = image_bytes((64, 32), "PNG")
SCHEMA = {"type": "object", "properties": {"choice": {"enum": ["A", "B", "C", "D"]}}}


def make_input(
    root: Path,
    *,
    backend: str = "main",
    dialect: str | None = None,
    role: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
    mode: str = "score_first_token",
    max_tokens: int = 1,
    logprobs: bool = True,
    output_format: str = "none",
    dropped: dict[str, str] | None = None,
    image: bytes | None = IMG,
    image_path: str | None = None,
) -> BuildInput:
    key = (str(root), backend)
    if key not in _BASE:  # loading a profile is slow: load once, copy per call
        _BASE[key] = dict_config(root, scorer=backend).values
    cfg = DictConfig(copy.deepcopy(_BASE[key]))
    if dialect is not None:
        cfg.set(f"vlm.backends.{backend}.dialect", dialect)
        if dialect == "openai_generic" and "thinking_off_wire" not in (extra or {}):
            # test-only value: the generic dialect needs the profile's own thinking-off fragment (N-3)
            cfg.set(f"vlm.backends.{backend}.thinking_off_wire", {"reasoning_effort": "none"})
    for path, value in (role or {}).items():
        cfg.set(f"vlm.roles.scorer.{path}", value)
    for path, value in (extra or {}).items():
        cfg.set(f"vlm.backends.{backend}.{path}", value)
    s = VlmSettings.from_config(cfg, root, ("scorer",))
    r, b = s.roles["scorer"], s.backends[backend]
    prepared = None
    if image is not None and r.image is not None:
        # An image role always has these settings (T-023 F1); narrow the Optional types for mypy.
        assert s.image_resample is not None and s.max_image_pixels is not None
        assert b.accepted_image_formats is not None
        prepared = prepare_image(
            image,
            max_side=s.image_max_side,
            resample=s.image_resample,
            max_image_pixels=s.max_image_pixels,
            fmt=r.image.format,
            jpeg_quality=r.image.jpeg_quality,
            accepted=frozenset(b.accepted_image_formats),
        )
    return BuildInput(
        backend=b,
        role=r,
        image=prepared,
        image_path=image_path,
        prompt_text="Which option?",
        effective_mode=mode,
        max_tokens=max_tokens,
        logprobs_requested=logprobs,
        output_format=output_format,
        schema=SCHEMA if output_format == "json_schema" else None,
        schema_name="structured_answer.v0",
        dropped=dropped or {},
    )


def built(root: Path, **kw: Any) -> tuple[dict[str, Any], dict[str, str]]:
    inp = make_input(root, **kw)
    req = get_adapter(inp.backend.provider).build(inp)
    return req.body, req.dropped


NEUTRAL = {
    "temperature": 0.0,
    "top_p": 1.0,
    "presence_penalty": 0.0,
    "frequency_penalty": 0.0,
    "seed": 0,
}


# ---- openai_compatible: three dialects ---------------------------------------------------------------------------------


def test_vlm_adapter_llama_server_default_scorer_request(root: Path) -> None:
    body, dropped = built(root, dialect="llama_server")
    msg = body.pop("messages")[0]
    assert body == {
        "model": "Qwen3.5-4B",
        "max_tokens": 1,
        **NEUTRAL,
        "top_k": 0,
        "min_p": 0.0,
        "repeat_penalty": 1.0,  # llama.cpp's own name for repetition_penalty (contracts/vlm-request.md)
        "logprobs": True,
        "top_logprobs": 20,
        "chat_template_kwargs": {"enable_thinking": False},  # thinking off, switch name from the profile
    }
    assert dropped == {}
    parts = msg["content"]  # image first, then the text
    assert parts[0]["type"] == "image_url" and parts[1] == {"type": "text", "text": "Which option?"}
    assert parts[0]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(IMG).decode()


def test_vlm_adapter_vllm_uses_its_own_names_and_effort_levels(root: Path) -> None:
    body, dropped = built(root, dialect="vllm")
    assert body["repetition_penalty"] == 1.0 and "repeat_penalty" not in body and dropped == {}
    low, d1 = built(root, dialect="vllm", role={"reasoning.effort": "low"})
    assert low["reasoning_effort"] == "low" and d1 == {}
    xhigh, d2 = built(root, dialect="vllm", role={"reasoning.effort": "xhigh"})
    assert "reasoning_effort" not in xhigh and "vLLM accepts" in d2["reasoning.effort"]


def test_vlm_adapter_generic_dialect_drops_what_the_openai_schema_lacks(root: Path) -> None:
    body, dropped = built(root, dialect="openai_generic")
    assert not {"top_k", "min_p", "repeat_penalty", "repetition_penalty", "chat_template_kwargs"} & set(body)
    assert set(dropped) == {"sampling.top_k", "sampling.min_p", "sampling.repetition_penalty"}
    assert body["reasoning_effort"] == "none"  # thinking off on the generic form


def test_vlm_adapter_openai_logprob_fields_and_unsupported_ones(root: Path) -> None:
    _, dropped = built(root, dialect="llama_server", role={"logprobs.answer_tokens_only": True})
    assert (
        "token ids" in dropped["logprobs.answer_tokens_only"]
    )  # no restriction without ids; logit_bias is not used
    body, dropped = built(root, dialect="llama_server", role={"logprobs.mode": "processed"})
    assert body["post_sampling_probs"] is True and dropped == {}
    _, dropped = built(root, dialect="vllm", role={"logprobs.mode": "processed"})
    assert "logprobs.mode" in dropped
    body, dropped = built(root, dialect="llama_server", logprobs=False)
    assert "logprobs" not in body and "top_logprobs" not in body and dropped == {}
    body, _ = built(root, dialect="llama_server", role={"logprobs.top_n": 0})
    assert body["logprobs"] is True and "top_logprobs" not in body


def test_vlm_adapter_openai_reasoning_budget_is_not_a_request_field(root: Path) -> None:
    _, dropped = built(
        root, dialect="llama_server", role={"reasoning.mode": "on", "reasoning.budget_tokens": 100}
    )
    assert "server flag" in dropped["reasoning.budget_tokens"]
    body, _ = built(root, dialect="llama_server", role={"reasoning.mode": "on"})
    assert body["chat_template_kwargs"] == {"enable_thinking": True}
    body, dropped = built(
        root, dialect="openai_generic", role={"reasoning.mode": "on", "reasoning.effort": "high"}
    )
    assert (
        body["reasoning_effort"] == "high" and "reasoning.mode" in dropped
    )  # no switch for "on" on this form


def test_vlm_adapter_openai_structured_output_and_extra_body_last(root: Path) -> None:
    body, _ = built(
        root,
        dialect="llama_server",
        output_format="json_schema",
        logprobs=False,
        extra={"extra_body": {"temperature": 0.9, "grammar_hint": "x"}},
    )
    rf = body["response_format"]
    assert (
        rf["type"] == "json_schema" and rf["json_schema"]["name"] == "structured_answer_v0"
    )  # the dot is not allowed
    assert rf["json_schema"]["strict"] is True and rf["json_schema"]["schema"] == SCHEMA
    assert (
        body["temperature"] == 0.9 and body["grammar_hint"] == "x"
    )  # merged last: the profile's extra_body wins
    obj, _ = built(root, dialect="vllm", output_format="json_object", logprobs=False)
    assert obj["response_format"] == {"type": "json_object"}


def test_vlm_adapter_file_url_transport_only_for_an_unchanged_absolute_path(
    root: Path, tmp_path: Path
) -> None:
    role = {"image.transport": "file_url"}
    path = str(tmp_path / "a.png")
    body, _ = built(root, dialect="llama_server", role=role, image_path=path)
    assert body["messages"][0]["content"][0]["image_url"]["url"].startswith("file:///")
    with pytest.raises(ImageTransportUnsupported, match="absolute image_path"):
        built(root, dialect="llama_server", role=role, image_path="relative/a.png")
    with pytest.raises(ImageTransportUnsupported):
        built(root, dialect="llama_server", role=role)
    big = image_bytes((3000, 2000), "PNG")
    with pytest.raises(ImageTransportUnsupported, match="resized copy"):
        built(root, dialect="llama_server", role=role, image=big, image_path=path, extra=None)


def test_vlm_adapter_extra_headers_and_auth_scheme(root: Path) -> None:
    inp = make_input(root, dialect="llama_server", extra={"extra_headers": {"x-team": "a"}})
    req = get_adapter("openai_compatible").build(inp)
    assert req.headers["x-team"] == "a" and req.headers["content-type"] == "application/json"
    assert req.auth is None  # the dev backend needs no key
    keyed = make_input(root, dialect="llama_server", extra={"api_key_file": ".secrets/main.key"})
    scheme = get_adapter("openai_compatible").build(keyed).auth
    assert scheme is not None and (scheme.name, scheme.prefix) == ("authorization", "Bearer ")


def test_vlm_adapter_openai_endpoint_joins_the_route(root: Path) -> None:
    b = make_input(root).backend
    ad = get_adapter("openai_compatible")
    assert ad.endpoint(b, "http://127.0.0.1:8080/v1") == "http://127.0.0.1:8080/v1/chat/completions"
    assert ad.endpoint(b, "http://127.0.0.1:8080/v1/") == "http://127.0.0.1:8080/v1/chat/completions"


# ---- anthropic ----------------------------------------------------------------------------------------------------------


def anthropic_built(root: Path, **kw: Any) -> tuple[dict[str, Any], dict[str, str]]:
    kw.setdefault("mode", "structured_answer")
    kw.setdefault("logprobs", False)
    kw.setdefault("output_format", "json_schema")
    kw.setdefault("max_tokens", 128)
    return built(root, backend="cloud_claude", **kw)


def test_vlm_adapter_anthropic_request_shape(root: Path) -> None:
    body, dropped = anthropic_built(root)
    msg = body.pop("messages")[0]
    assert msg["content"][0] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(IMG).decode()},
    }
    assert msg["content"][1] == {"type": "text", "text": "Which option?"}
    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 128
    assert body["temperature"] == 0.0 and body["top_p"] == 1.0 and body["top_k"] == 0
    assert body["thinking"] == {
        "type": "disabled"
    }  # never omitted: an omitted field means adaptive thinking (N127)
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}}
    assert not {"seed", "min_p", "stop_sequences", "presence_penalty", "logprobs"} & set(body)
    assert set(dropped) == {
        "sampling.min_p",
        "sampling.presence_penalty",
        "sampling.frequency_penalty",
        "sampling.repetition_penalty",
        "sampling.seed",
        "output.strict",
    }


def test_vlm_adapter_anthropic_logprobs_are_unsupported_and_warned(root: Path) -> None:
    body, dropped = anthropic_built(root, logprobs=True, mode="score_first_token", output_format="none")
    assert "logprobs" not in body and "token logprobs" in dropped["logprobs.enabled"]
    assert "output_config" not in body


def test_vlm_adapter_anthropic_reasoning_mapping(root: Path) -> None:
    body, d = anthropic_built(
        root, role={"reasoning.mode": "on", "reasoning.effort": "high", "reasoning.budget_tokens": 2048}
    )
    assert body["thinking"] == {"type": "enabled", "budget_tokens": 2048}
    assert body["output_config"]["effort"] == "high" and "reasoning.budget_tokens" not in d
    body, _ = anthropic_built(root, role={"reasoning.mode": "on"})
    assert body["thinking"] == {"type": "adaptive"}
    body, d = anthropic_built(root, role={"reasoning.mode": "auto"})
    assert "thinking" not in body
    _, d = anthropic_built(root, role={"reasoning.effort": "high"})  # thinking off + an effort level
    assert "ignored while thinking is off" in d["reasoning.effort"]
    _, d = anthropic_built(root, role={"reasoning.mode": "on", "reasoning.effort": "minimal"})
    assert "reasoning.effort" in d
    _, d = anthropic_built(root, role={"reasoning.budget_tokens": 5})
    assert "reasoning.budget_tokens" in d  # a budget while thinking is off


def test_vlm_adapter_anthropic_stop_json_object_and_headers(root: Path) -> None:
    body, _ = anthropic_built(root, role={"sampling.stop": ["END"]})
    assert body["stop_sequences"] == ["END"]
    body, d = anthropic_built(root, output_format="json_object")
    assert "output_config" not in body and "no json_object mode" in d["output.format"]
    inp = make_input(
        root, backend="cloud_claude", mode="structured_answer", logprobs=False, output_format="json_schema"
    )
    req = get_adapter("anthropic").build(inp)
    assert (
        req.headers["anthropic-version"] == "2026-10-21"
    )  # from the profile's extra_headers, not from the source
    assert req.auth is not None and (req.auth.name, req.auth.prefix) == ("x-api-key", "")
    ad = get_adapter("anthropic")
    assert ad.endpoint(inp.backend, None) == "https://api.anthropic.com/v1/messages"
    assert ad.endpoint(inp.backend, "http://127.0.0.1:1/") == "http://127.0.0.1:1/v1/messages"
    bare = make_input(
        root,
        backend="cloud_claude",
        extra={"extra_headers": {}},
        mode="structured_answer",
        logprobs=False,
        output_format="json_schema",
    )
    assert "anthropic-version" not in get_adapter("anthropic").build(bare).headers  # no version of its own


# ---- gemini -------------------------------------------------------------------------------------------------------------


def gemini_built(root: Path, **kw: Any) -> tuple[dict[str, Any], dict[str, str]]:
    return built(root, backend="cloud_gemini", **kw)


def test_vlm_adapter_gemini_request_shape(root: Path) -> None:
    body, dropped = gemini_built(root, max_tokens=1)
    part0, part1 = body["contents"][0]["parts"]
    assert part0 == {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(IMG).decode()}}
    assert part1 == {"text": "Which option?"}
    gen = body["generationConfig"]
    assert gen == {
        "maxOutputTokens": 1,
        "temperature": 0.0,
        "topP": 1.0,
        "topK": 0,
        "presencePenalty": 0.0,
        "frequencyPenalty": 0.0,
        "seed": 0,
        "responseLogprobs": True,
        "logprobs": 20,
        "thinkingConfig": {"thinkingBudget": 0},
    }
    assert set(dropped) == {"sampling.min_p", "sampling.repetition_penalty"}


def test_vlm_adapter_gemini_structured_and_reasoning(root: Path) -> None:
    body, d = gemini_built(
        root, mode="structured_answer", logprobs=False, output_format="json_schema", max_tokens=64
    )
    gen = body["generationConfig"]
    assert gen["responseMimeType"] == "application/json" and gen["responseJsonSchema"] == SCHEMA
    assert "responseLogprobs" not in gen and "output.strict" in d
    body, d = gemini_built(root, role={"reasoning.mode": "on", "reasoning.effort": "medium"}, logprobs=False)
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MEDIUM"} and "reasoning.mode" in d
    body, d = gemini_built(
        root, role={"reasoning.mode": "on", "reasoning.budget_tokens": 300}, logprobs=False
    )
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 300}
    _, d = gemini_built(root, role={"reasoning.mode": "on", "reasoning.effort": "max"}, logprobs=False)
    assert "reasoning.effort" in d
    _, d = gemini_built(root, role={"logprobs.mode": "processed", "logprobs.answer_tokens_only": True})
    assert {"logprobs.mode", "logprobs.answer_tokens_only"} <= set(d)


def test_vlm_adapter_gemini_endpoint_auth_and_model_id(root: Path) -> None:
    inp = make_input(root, backend="cloud_gemini")
    ad = get_adapter("gemini")
    assert ad.endpoint(inp.backend, None) == (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent"
    )
    auth = ad.auth(inp.backend)
    assert auth is not None and auth.name == "x-goog-api-key"  # a header, never `?key=` in the URL
    import dataclasses

    for bad in ("a/b", "m:generate", "m?key=1", "", "../x"):
        with pytest.raises(VlmConfigError, match="not usable in the Gemini URL path"):
            ad.endpoint(dataclasses.replace(inp.backend, model_id=bad), None)


# ---- every field is sent or warned, for every adapter --------------------------------------------------------------------

values_sampling = st.fixed_dictionaries(
    {
        "temperature": st.one_of(st.none(), st.floats(0, 2)),
        "top_p": st.one_of(st.none(), st.floats(0.01, 1)),
        "top_k": st.one_of(st.none(), st.integers(0, 100)),
        "min_p": st.one_of(st.none(), st.floats(0, 1)),
        "presence_penalty": st.one_of(st.none(), st.floats(-2, 2)),
        "frequency_penalty": st.one_of(st.none(), st.floats(-2, 2)),
        "repetition_penalty": st.one_of(st.none(), st.floats(0.5, 2)),
        "seed": st.one_of(st.none(), st.integers(0, 10)),
        "stop": st.lists(st.text(min_size=1, max_size=3), max_size=2),
    }
)
CASES = [
    ("main", "llama_server"),
    ("main", "vllm"),
    ("main", "openai_generic"),
    ("cloud_claude", None),
    ("cloud_gemini", None),
]


def requested(inp: BuildInput, field: str) -> bool:
    r, lr = inp.role, inp.logprobs_requested
    if field == "max_tokens":
        return True
    group, _, key = field.partition(".")
    if group == "sampling":
        value = r.sampling[key]
        return value is not None and not (key == "stop" and not value)
    if group == "logprobs":
        v = r.logprobs
        return bool(
            lr
            and {
                "enabled": True,
                "top_n": v["top_n"] > 0,
                "mode": v["mode"] == "processed",
                "answer_tokens_only": v["answer_tokens_only"],
            }[key]
        )
    if field == "reasoning.mode":
        return bool(r.reasoning["mode"] != "auto")
    if field == "reasoning.effort":
        return bool(r.reasoning["effort"] != "backend_default")
    if field == "reasoning.budget_tokens":
        return r.reasoning["budget_tokens"] is not None
    if field == "output.format":
        return inp.output_format != "none"
    if field == "output.strict":
        return inp.output_format == "json_schema" and bool(r.output["strict"])
    raise AssertionError(field)


@pytest.mark.parametrize(("backend", "dialect"), CASES, ids=[f"{b}-{d}" for b, d in CASES])
@given(
    sampling=values_sampling,
    reasoning=st.fixed_dictionaries(
        {
            "mode": st.sampled_from(["off", "on", "auto"]),
            "effort": st.sampled_from(
                ["none", "minimal", "low", "medium", "high", "xhigh", "max", "backend_default"]
            ),
            "budget_tokens": st.one_of(st.none(), st.integers(0, 5000)),
        }
    ),
    logprobs=st.fixed_dictionaries(
        {
            "enabled": st.booleans(),
            "top_n": st.integers(0, 20),
            "mode": st.sampled_from(["raw", "processed"]),
            "answer_tokens_only": st.booleans(),
        }
    ),
    fmt=st.sampled_from(["none", "json_object", "json_schema"]),
    strict=st.booleans(),
    want_lp=st.booleans(),
    learned=st.sets(st.sampled_from([f for f in FIELDS if f != "max_tokens"]), max_size=4),
)
def test_vlm_adapter_every_requested_field_is_sent_or_warned_property(
    tmp_path_factory: pytest.TempPathFactory,
    backend: str,
    dialect: str | None,
    sampling: dict[str, Any],
    reasoning: dict[str, Any],
    logprobs: dict[str, Any],
    fmt: str,
    strict: bool,
    want_lp: bool,
    learned: set[str],
) -> None:
    """Rule 2 of contracts/vlm-request.md, for every adapter and dialect: nothing requested vanishes silently."""
    root = _shared_root(tmp_path_factory)
    inp = make_input(
        root,
        backend=backend,
        dialect=dialect,
        role={
            **{f"sampling.{k}": v for k, v in sampling.items()},
            **{f"reasoning.{k}": v for k, v in reasoning.items()},
            **{f"logprobs.{k}": v for k, v in logprobs.items()},
            "output.strict": strict,
        },
        output_format=fmt,
        logprobs=want_lp,
        dropped={f: "learned in this test" for f in learned},
    )
    req = get_adapter(inp.backend.provider).build(
        inp
    )  # Mapper.finish() raises if a field was not accounted for
    sent_fields = set(req.wire_to_field.values())
    for field in FIELDS:
        sub_of_dropped_logprobs = (
            field.startswith("logprobs.")
            and field != "logprobs.enabled"
            and ("logprobs.enabled" not in sent_fields)
        )  # the sub-settings of a logprobs request that was not sent are not requested either
        if requested(inp, field) and not sub_of_dropped_logprobs:
            assert field in req.dropped or field in sent_fields, f"{field} vanished without a warning"
    assert set(req.dropped) <= set(FIELDS) and all(req.dropped.values())
    assert all(f in req.required_fields or f not in learned or f in req.dropped for f in sent_fields)
    json.dumps(req.body)  # the body is always valid JSON


_ROOT: dict[str, Path] = {}


def _shared_root(factory: pytest.TempPathFactory) -> Path:
    from vlm_helpers import new_root

    if "r" not in _ROOT:
        _ROOT["r"] = new_root(factory.mktemp("adapters"))
    return _ROOT["r"]


def test_vlm_adapter_learned_drop_removes_the_field_and_reports_it(root: Path) -> None:
    body, dropped = built(
        root, dialect="llama_server", dropped={"sampling.top_k": "the provider rejected it"}
    )
    assert "top_k" not in body and dropped["sampling.top_k"] == "the provider rejected it"


def test_vlm_adapter_required_fields_ignore_a_learned_drop(root: Path) -> None:
    """max_tokens and a thinking-off switch cannot be dropped: a request without them means something else."""
    body, dropped = built(root, dialect="llama_server", dropped={"max_tokens": "x", "reasoning.mode": "x"})
    assert (
        body["max_tokens"] == 1
        and body["chat_template_kwargs"] == {"enable_thinking": False}
        and dropped == {}
    )
    body, _ = anthropic_built(root, dropped={"reasoning.mode": "x"})
    assert body["thinking"] == {"type": "disabled"}
    body, _ = gemini_built(root, dropped={"reasoning.mode": "x"})
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


# ---- response parsers ----------------------------------------------------------------------------------------------------


def test_vlm_adapter_openai_parse_logprobs_and_text() -> None:
    p = get_adapter("openai_compatible").parse(openai_reply({"C": 0.7, "A": 0.2, "B": 0.1}))
    assert (
        p.first_token == "C"
        and p.text == "C"
        and not p.refused
        and p.usage
        == {
            "prompt_tokens": 7,
            "completion_tokens": 1,
            "total_tokens": 8,
        }
    )
    assert p.entries is not None and ("A", pytest.approx(math.log(0.2))) in [
        (t, pytest.approx(v)) for t, v in p.entries
    ]
    none = get_adapter("openai_compatible").parse(openai_reply(None, content="hello"))
    assert none.entries is None and none.first_token is None and none.text == "hello"


def test_vlm_adapter_openai_parse_refusals_and_part_lists() -> None:
    ad = get_adapter("openai_compatible")
    r = ad.parse(openai_reply(None, content="", refusal="cannot help"))
    assert r.refused and r.refusal_reason == "refusal"
    f = ad.parse(openai_reply(None, content="", finish="content_filter"))
    assert f.refused and f.refusal_reason == "content_filter"
    parts = openai_reply(None)
    parts["choices"][0]["message"]["content"] = [
        {"type": "text", "text": "a"},
        {"type": "image", "x": 1},
        {"type": "text", "text": "b"},
    ]
    assert ad.parse(parts).text == "ab"
    empty = openai_reply(None)
    empty["choices"][0]["logprobs"] = {"content": []}
    assert ad.parse(empty).entries is None  # an empty content list is "no logprobs", not an error


@pytest.mark.parametrize(
    "doc",
    [
        [],
        {},
        {"choices": []},
        {"choices": [1]},
        {"choices": [{"message": "x"}]},
        {"choices": [{"message": {"content": 5}}]},
        {"choices": [{"message": {"content": "x"}, "logprobs": "bad"}]},
        {"choices": [{"message": {"content": "x"}, "logprobs": {"content": [1]}}]},
        {
            "choices": [
                {"message": {"content": "x"}, "logprobs": {"content": [{"token": "A", "logprob": 0.5}]}}
            ]
        },
        {
            "choices": [
                {"message": {"content": "x"}, "logprobs": {"content": [{"token": "A", "logprob": "-1"}]}}
            ]
        },
        {
            "choices": [
                {"message": {"content": "x"}, "logprobs": {"content": [{"token": 3, "logprob": -1.0}]}}
            ]
        },
        {
            "choices": [
                {
                    "message": {"content": "x"},
                    "logprobs": {"content": [{"token": "A", "logprob": -1.0, "top_logprobs": {}}]},
                }
            ]
        },
        {
            "choices": [
                {
                    "message": {"content": "x"},
                    "logprobs": {
                        "content": [
                            {"token": "A", "logprob": -1.0, "top_logprobs": [{"token": "B", "logprob": None}]}
                        ]
                    },
                }
            ]
        },
    ],
)
def test_vlm_adapter_openai_malformed_answers_are_named(doc: Any) -> None:
    with pytest.raises(MalformedResponse):
        get_adapter("openai_compatible").parse(doc)


def test_vlm_adapter_anthropic_parse() -> None:
    ad = get_adapter("anthropic")
    ok = ad.parse(anthropic_reply(STRUCTURED_OK))
    assert ok.text == STRUCTURED_OK and ok.entries is None and ok.first_token is None and not ok.refused
    assert ok.usage == {"input_tokens": 9, "output_tokens": 4}
    refused = ad.parse(
        anthropic_reply("", stop_reason="refusal")
    )  # assumption (N127): the value of a refusal
    assert refused.refused and refused.refusal_reason == "refusal"
    mixed = {
        "content": [
            {"type": "thinking", "thinking": "hmm"},
            {"type": "text", "text": "a"},
            {"type": "text", "text": "b"},
        ]
    }
    assert ad.parse(mixed).text == "ab"
    bad_bodies: list[Any] = [[], {}, {"content": "x"}]
    for bad in bad_bodies:
        with pytest.raises(MalformedResponse):
            ad.parse(bad)


def test_vlm_adapter_gemini_parse_both_topcandidates_nestings_and_blocks() -> None:
    ad = get_adapter("gemini")
    for nested in (True, False):
        p = ad.parse(gemini_reply("C", probs={"C": 0.6, "A": 0.3}, nested=nested))
        assert (
            p.first_token == "C" and p.entries is not None and len(p.entries) == 3
        )  # chosen + two top entries
    plain = ad.parse(gemini_reply("hi"))
    assert plain.entries is None and plain.text == "hi"
    blocked = ad.parse({"promptFeedback": {"blockReason": "IMAGE_SAFETY"}})
    assert blocked.refused and blocked.refusal_reason == "IMAGE_SAFETY"
    safety = ad.parse({"candidates": [{"finishReason": "SAFETY"}]})
    assert safety.refused and safety.refusal_reason == "SAFETY"
    thought = ad.parse(
        {"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True}, {"text": "A"}]}}]}
    )
    assert thought.text == "A"
    bad_bodies: list[Any] = [
        [],
        {},
        {"candidates": ["x"]},
        {"candidates": [{"content": {"parts": "x"}}]},
        {"candidates": [{"logprobsResult": {"chosenCandidates": [{"token": "A", "logProbability": 3.0}]}}]},
    ]
    for bad in bad_bodies:
        with pytest.raises(MalformedResponse):
            ad.parse(bad)


HUGE = 10**400  # a JSON integer larger than any float: `math.isnan` and `float()` raise OverflowError on it
json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.sampled_from([HUGE, -HUGE])
    | st.floats(allow_nan=False)
    | st.text(max_size=8),
    lambda children: (
        st.lists(children, max_size=4) | st.dictionaries(st.text(max_size=8), children, max_size=4)
    ),
    max_leaves=25,
)
_TEXT_BLOCK = {"type": "text", "text": "C"}
json_like_answers = st.one_of(
    json_values,
    st.fixed_dictionaries(
        {
            "choices": st.lists(
                st.fixed_dictionaries({"message": json_values, "logprobs": json_values}), max_size=2
            )
        }
    ),
    # every provider value that is compared or used as a key, of any JSON type, inside an otherwise valid answer
    # (P2-2: an unhashable `finishReason` raised TypeError in the Gemini parser)
    st.fixed_dictionaries(
        {
            "choices": st.lists(
                st.fixed_dictionaries(
                    {
                        "finish_reason": json_values,
                        "message": st.fixed_dictionaries(
                            {"content": json_values, "refusal": json_values, "role": json_values}
                        ),
                        "logprobs": json_values,
                    }
                ),
                min_size=1,
                max_size=2,
            ),
            "usage": json_values,
        }
    ),
    st.fixed_dictionaries({"content": json_values, "stop_reason": json_values}),
    st.fixed_dictionaries(
        {
            "content": st.lists(st.just(_TEXT_BLOCK) | json_values, max_size=3),
            "stop_reason": json_values,
            "usage": json_values,
        }
    ),
    st.fixed_dictionaries(
        {
            "candidates": st.lists(
                st.fixed_dictionaries({"content": json_values, "logprobsResult": json_values}), max_size=2
            ),
            "promptFeedback": json_values,
        }
    ),
    st.fixed_dictionaries(
        {
            "candidates": st.lists(
                st.fixed_dictionaries(
                    {
                        "content": st.just({"parts": [{"text": "C"}]}) | json_values,
                        "finishReason": json_values,
                        "logprobsResult": json_values,
                    }
                ),
                min_size=1,
                max_size=2,
            ),
            "promptFeedback": json_values,
            "usageMetadata": json_values,
        }
    ),
)


@pytest.mark.parametrize("provider", ["openai_compatible", "anthropic", "gemini"])
@given(doc=json_like_answers)
def test_vlm_adapter_parsers_raise_only_malformed_response_property(provider: str, doc: Any) -> None:
    """Whatever JSON a server sends, a parser returns a result or raises `MalformedResponse`: never anything else."""
    try:
        get_adapter(provider).parse(doc)
    except MalformedResponse:
        pass


@pytest.mark.parametrize(
    ("provider", "doc"),
    [
        ("gemini", {"candidates": [{"content": {"parts": [{"text": "C"}]}, "finishReason": ["SAFETY"]}]}),
        ("gemini", {"candidates": [{"content": {"parts": [{"text": "C"}]}, "finishReason": {"x": 1}}]}),
        ("gemini", {"promptFeedback": {"blockReason": ["OTHER"]}}),
        ("anthropic", {"content": [{"type": "text", "text": "C"}], "stop_reason": ["refusal"]}),
        ("openai_compatible", {"choices": [{"message": {"content": "C"}, "finish_reason": ["stop"]}]}),
        (
            "openai_compatible",
            {
                "choices": [
                    {
                        "message": {"content": "C"},
                        "logprobs": {"content": [{"token": "A", "logprob": HUGE}]},
                    }
                ]
            },
        ),
    ],
)
def test_vlm_adapter_unhashable_or_huge_provider_values_are_a_named_outcome_not_a_type_error(
    provider: str, doc: Any
) -> None:
    """P2-2 and its class: a provider value of the wrong JSON type is read as 'not the documented shape' or ignored."""
    try:
        parsed = get_adapter(provider).parse(doc)
    except MalformedResponse:
        return
    assert parsed.text in ("C", None)


def full_request(root: Path, **kw: Any) -> Any:
    inp = make_input(root, **kw)
    return get_adapter(inp.backend.provider).build(inp)


# ---- extra_body: deep merge, warned overrides, refused removals (P2-3) ------------------------------------------------------


def test_vlm_adapter_extra_body_is_merged_key_by_key_never_replacing_what_was_built(root: Path) -> None:
    """The reviewer's reproductions: a Gemini field inside `generationConfig` used to remove `maxOutputTokens`,
    `logprobs` and the thinking switch; a `chat_template_kwargs` flag used to remove `enable_thinking`."""
    gem = full_request(
        root,
        backend="cloud_gemini",
        extra={"extra_body": {"generationConfig": {"mediaResolution": "MEDIA_RESOLUTION_LOW"}}},
    )
    cfg = gem.body["generationConfig"]
    assert cfg["mediaResolution"] == "MEDIA_RESOLUTION_LOW"
    assert cfg["maxOutputTokens"] == 1 and cfg["thinkingConfig"] == {"thinkingBudget": 0}
    assert cfg["responseLogprobs"] is True and cfg["logprobs"] == 20 and gem.overridden == {}
    llama = full_request(
        root, dialect="llama_server", extra={"extra_body": {"chat_template_kwargs": {"other_flag": True}}}
    )
    assert llama.body["chat_template_kwargs"] == {"enable_thinking": False, "other_flag": True}
    assert llama.overridden == {}
    claude = full_request(
        root,
        backend="cloud_claude",
        mode="structured_answer",
        output_format="json_schema",
        logprobs=False,
        max_tokens=128,
        extra={"extra_body": {"output_config": {"effort": "low"}, "metadata": {"user_id": "u"}}},
    )
    assert claude.body["output_config"]["format"]["type"] == "json_schema"
    assert claude.body["output_config"]["effort"] == "low" and claude.body["metadata"] == {"user_id": "u"}
    assert claude.body["thinking"] == {"type": "disabled"} and claude.overridden == {}


@pytest.mark.parametrize(
    ("kw", "path", "wire_path", "value"),
    [
        (
            {"backend": "cloud_gemini"},
            "generationConfig.temperature",
            ("generationConfig", "temperature"),
            0.9,
        ),
        ({"dialect": "llama_server"}, "temperature", ("temperature",), 0.9),
        ({"backend": "cloud_claude", "max_tokens": 128}, "temperature", ("temperature",), 0.9),
    ],
)
def test_vlm_adapter_an_override_of_a_built_field_is_kept_and_named_in_a_warning_entry(
    root: Path, kw: dict[str, Any], path: str, wire_path: tuple[str, ...], value: float
) -> None:
    backend = kw.get("backend", "main")
    nested: Any = value
    for key in reversed(wire_path):
        nested = {key: nested}
    request = full_request(root, extra={"extra_body": nested}, **kw)
    node: Any = request.body
    for key in wire_path:
        node = node[key]
    assert node == value  # the profile wins (contracts/vlm-request.md rule 2) ...
    (profile_field, what) = next(iter(request.overridden.items()))
    assert profile_field == f"vlm.backends.{backend}.extra_body.{path}"  # ... and the warning names its field
    assert "sampling.temperature" in what and len(request.overridden) == 1


@pytest.mark.parametrize(
    ("kw", "extra_body", "why"),
    [
        ({"dialect": "llama_server"}, {"chat_template_kwargs": {"enable_thinking": True}}, "reasoning.mode"),
        ({"dialect": "llama_server"}, {"chat_template_kwargs": 5}, "reasoning.mode"),
        ({"dialect": "llama_server"}, {"max_tokens": 99}, "max_tokens"),
        ({"dialect": "llama_server"}, {"model": "other"}, "model"),
        ({"dialect": "llama_server"}, {"messages": []}, "messages"),
        ({"dialect": "openai_generic"}, {"reasoning_effort": "high"}, "reasoning.mode"),
        (
            {"backend": "cloud_claude", "max_tokens": 128},
            {"thinking": {"type": "adaptive"}},
            "reasoning.mode",
        ),
        ({"backend": "cloud_claude", "max_tokens": 128}, {"thinking": None}, "reasoning.mode"),
        ({"backend": "cloud_claude", "max_tokens": 128}, {"max_tokens": 5}, "max_tokens"),
        ({"backend": "cloud_claude", "max_tokens": 128}, {"model": "x"}, "model"),
        ({"backend": "cloud_gemini"}, {"generationConfig": 5}, "required field"),
        (
            {"backend": "cloud_gemini"},
            {"generationConfig": {"thinkingConfig": {"thinkingBudget": 1000}}},
            "reasoning.mode",
        ),
        ({"backend": "cloud_gemini"}, {"generationConfig": {"maxOutputTokens": 9}}, "max_tokens"),
        ({"backend": "cloud_gemini"}, {"contents": []}, "contents"),
        # N-2: a protected object is protected as a whole: addition, replacement, type change, removal
        (
            {"backend": "cloud_claude", "max_tokens": 128},
            {"thinking": {"budget_tokens": 1024}},
            "reasoning.mode",
        ),
        ({"backend": "cloud_claude", "max_tokens": 128}, {"thinking": {"type": "enabled"}}, "reasoning.mode"),
        ({"backend": "cloud_claude", "max_tokens": 128}, {"thinking": "off"}, "reasoning.mode"),
        ({"backend": "cloud_claude", "max_tokens": 128}, {"thinking": {}}, "reasoning.mode"),
        (
            {"backend": "cloud_gemini"},
            {"generationConfig": {"thinkingConfig": {"thinkingLevel": "HIGH"}}},
            "reasoning.mode",
        ),
        ({"backend": "cloud_gemini"}, {"generationConfig": {"thinkingConfig": 0}}, "reasoning.mode"),
        ({"backend": "cloud_gemini"}, {"generationConfig": {"thinkingConfig": None}}, "reasoning.mode"),
        ({"backend": "cloud_gemini"}, {"generationConfig": {"thinkingConfig": {}}}, "reasoning.mode"),
        ({"dialect": "llama_server"}, {"chat_template_kwargs": {"enable_thinking": "no"}}, "reasoning.mode"),
        ({"dialect": "llama_server"}, {"chat_template_kwargs": None}, "reasoning.mode"),
        ({"dialect": "vllm"}, {"chat_template_kwargs": {"enable_thinking": True}}, "reasoning.mode"),
        ({"dialect": "openai_generic"}, {"reasoning_effort": {"level": "high"}}, "reasoning.mode"),
        ({"dialect": "openai_generic"}, {"reasoning_effort": None}, "reasoning.mode"),
    ],
)
def test_vlm_adapter_an_override_that_removes_or_changes_a_required_field_is_refused(
    root: Path, kw: dict[str, Any], extra_body: dict[str, Any], why: str
) -> None:
    """The thinking-off switch, `max_tokens`, the model and the messages: a request without them means something
    else (R-006), so the build refuses and names the profile field."""
    with pytest.raises(VlmConfigError, match=rf"extra_body.*{why}"):
        full_request(root, extra={"extra_body": extra_body}, **kw)


def test_vlm_adapter_the_thinking_switch_may_be_changed_while_reasoning_is_not_off(root: Path) -> None:
    """Only a switch the request needs is guarded: with `reasoning.mode: on` the field is not required."""
    request = full_request(
        root,
        dialect="llama_server",
        role={"reasoning.mode": "on"},
        extra={"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}},
    )
    assert request.body["chat_template_kwargs"] == {"enable_thinking": False}
    assert list(request.overridden) == ["vlm.backends.main.extra_body.chat_template_kwargs.enable_thinking"]


def test_vlm_adapter_an_extra_header_that_names_a_default_one_replaces_it_once_and_is_named(
    root: Path,
) -> None:
    request = full_request(
        root,
        dialect="llama_server",
        extra={"extra_headers": {"Content-Type": "application/x-test", "x-a": "b"}},
    )
    names = [k.lower() for k in request.headers]
    assert names.count("content-type") == 1 and request.headers["Content-Type"] == "application/x-test"
    assert request.headers["accept"] == "application/json" and request.headers["x-a"] == "b"
    assert list(request.overridden) == ["vlm.backends.main.extra_headers.Content-Type"]


def test_vlm_adapter_anthropic_thinking_off_value_comes_from_the_profile(root: Path) -> None:
    """P3-5: Haiku 5.5 takes `disabled`, Sonnet 5.5 needs `between_tools` (N127): the value is the user's."""
    for wire in ({"type": "disabled"}, {"type": "between_tools"}, {"type": "x", "extra": "y"}):
        body, _ = anthropic_built(root, extra={"thinking_off_wire": {"thinking": wire}})
        assert body["thinking"] == wire and body["thinking"] is not wire
    body, _ = anthropic_built(root, role={"reasoning.mode": "on"})
    assert body["thinking"] == {"type": "adaptive"}  # the off value is only used while thinking is off


def test_vlm_adapter_gemini_and_generic_thinking_off_come_from_the_profile_too(root: Path) -> None:
    """N-3: `thinkingBudget: 0` and `reasoning_effort: "none"` were typed in source although they depend on the
    model; the fragment is the profile's and the adapter types neither the path nor the value."""
    for fragment in (
        {"generationConfig": {"thinkingConfig": {"thinkingBudget": 0}}},
        {"generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}}},
        {"generationConfig": {"thinkingConfig": {"includeThoughts": False, "thinkingBudget": 128}}},
    ):
        request = full_request(root, backend="cloud_gemini", extra={"thinking_off_wire": fragment})
        assert (
            request.body["generationConfig"]["thinkingConfig"]
            == fragment["generationConfig"]["thinkingConfig"]
        )
        assert request.body["generationConfig"]["maxOutputTokens"] == 1  # merged into what was built
        assert "reasoning.mode" in request.required_fields
    for wire in ({"reasoning_effort": "none"}, {"reasoning_effort": "minimal"}, {"think": False}):
        request = full_request(root, dialect="openai_generic", extra={"thinking_off_wire": wire})
        assert {k: request.body[k] for k in wire} == wire and "reasoning.mode" in request.required_fields
    # no fragment typed in the source: a gemini request with thinking not off carries no thinkingConfig value of ours
    on = full_request(root, backend="cloud_gemini", role={"reasoning.mode": "auto"})
    assert "thinkingConfig" not in on.body["generationConfig"]


def test_vlm_adapter_the_template_dialects_keep_their_documented_switch(root: Path) -> None:
    """`llama_server` and `vllm` take `chat_template_kwargs {<template_kwargs_key>: bool}` (N129): nothing to configure."""
    for dialect in ("llama_server", "vllm"):
        request = full_request(root, dialect=dialect)
        assert request.body["chat_template_kwargs"] == {"enable_thinking": False}
        assert "reasoning_effort" not in request.body


def test_vlm_adapter_a_fragment_may_not_replace_a_value_the_client_built(root: Path) -> None:
    with pytest.raises(VlmConfigError, match=r"thinking_off_wire.*maxOutputTokens"):
        full_request(
            root,
            backend="cloud_gemini",
            extra={"thinking_off_wire": {"generationConfig": {"maxOutputTokens": 5}}},
        )


# ---- 400 bodies: which field is named -------------------------------------------------------------------------------------

WIRES = ["temperature", "top_k", "output_config.format", "thinkingBudget", "seed"]


@pytest.mark.parametrize(
    ("doc", "expected"),
    [
        ({"error": {"param": "top_k", "message": "bad"}}, "top_k"),
        ({"error": {"param": "output_config.format", "message": "bad"}}, "output_config.format"),
        ({"error": {"param": "format", "message": "bad"}}, "output_config.format"),  # a bare last segment
        ({"error": {"message": "Unsupported value: 'seed' is not allowed"}}, "seed"),
        (
            {"error": {"message": "temperature and seed are not both allowed"}},
            None,
        ),  # two named: nothing is guessed
        ({"error": {"message": "invalid image format"}}, None),  # prose is not a field name
        ({"error": {"message": "the field top_kk is unknown"}}, None),  # whole tokens only
        (
            {"error": {"message": "the field top_kế is unknown"}},
            None,
        ),  # a non-ASCII letter after: one longer word
        (
            {"error": {"message": "the field ẽseed is unknown"}},
            None,
        ),  # a non-ASCII letter before: one longer word
        ({"error": {"message": "“seed” is not allowed"}}, "seed"),  # non-ASCII punctuation is an edge
        ({"error": {"message": "output_config.format: schema not supported"}}, "output_config.format"),
        (
            {
                "error": {
                    "details": [{"fieldViolations": [{"field": "generation_config.thinking_budget"}]}],
                    "message": "x",
                }
            },
            "thinkingBudget",
        ),
        (
            {"error": {"param": "top_k", "message": "seed is wrong too"}},
            "top_k",
        ),  # a structured param wins over prose
        ({"error": {"param": "nothing_we_sent", "message": "seed"}}, "seed"),
        ({"error": "plain string"}, None),
        ({"message": "top_k"}, None),
        ([], None),
        (None, None),
    ],
)
def test_vlm_adapter_named_field_in_a_400_body(doc: Any, expected: str | None) -> None:
    assert named_field(doc, WIRES) == expected


@given(doc=json_values)
def test_vlm_adapter_named_field_never_raises_property(doc: Any) -> None:
    result = named_field(doc, WIRES)
    assert result is None or result in WIRES
