"""T-ANTHFIX: the Anthropic and Gemini requests are built from documented rules, and what a rejection teaches is kept.

Class of the facts under test: Claude API version 2026-10-21 takes no `temperature`, `top_p` or `top_k` (N127,
documented, versioning page) and its structured-output grammar takes no numerical or string constraint keyword
(N127, documented); the Gemini keyword rows are `assumption` (N128). Every provider here is a loopback TEST DOUBLE: it
shows what the client sends, never that a provider accepts it."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.storage import Storage
from curation.vlm import Outcome, ProviderRejected, VlmClient, VlmRequest, VlmSettings
from curation.vlm.adapters import get_adapter
from curation.vlm.adapters.anthropic import UNSUPPORTED_SCHEMA_KEYWORDS as CLAUDE_KEYWORDS
from curation.vlm.adapters.base import BuildInput, wire_schema
from curation.vlm.adapters.gemini import UNSUPPORTED_SCHEMA_KEYWORDS as GEMINI_KEYWORDS
from curation.vlm.images import prepare_image
from curation.vlm.scoring import SchemaInvalid, load_schema, validate_against
from curation.vlm.secret import ERROR_TEXT_CHARS
from curation.vlm.stage import result_of
from doubles import STRUCTURED_OK, Double, Reply, anthropic_reply, gemini_reply, openai_reply
from vlm_helpers import DUMMY_KEYS, FOUR, LETTERS, image_bytes, make_profile, write_key

KEY = "sk-DUMMY-anthfix-7788"
IMG = image_bytes((64, 32), "PNG")
SAMPLING_KEYS = ("temperature", "top_p", "top_k")
OTHER_SAMPLING = ("min_p", "presence_penalty", "frequency_penalty", "repetition_penalty", "seed")


def claude_example(data: dict[str, Any]) -> None:
    """What the shipped example says for a role bound to `cloud_claude`: `sampling_fields: [stop]`, every other key null."""
    data["vlm"]["backends"]["cloud_claude"]["sampling_fields"] = ["stop"]
    sampling = data["vlm"]["roles"]["scorer"]["sampling"]
    for key in (*SAMPLING_KEYS, *OTHER_SAMPLING):
        sampling[key] = None
    sampling["stop"] = []


def gemini_example(data: dict[str, Any]) -> None:
    """A Gemini-bound scorer in `structured_answer` mode with no sampling value (the 5-call budget profile)."""
    data["vlm"]["backends"]["cloud_gemini"]["sampling_fields"] = [
        "temperature",
        "top_p",
        "top_k",
        "presence_penalty",
        "frequency_penalty",
        "seed",
        "stop",
    ]
    sampling = data["vlm"]["roles"]["scorer"]["sampling"]
    for key in (*SAMPLING_KEYS, *OTHER_SAMPLING):
        sampling[key] = None
    sampling["stop"] = []
    data["vlm"]["roles"]["scorer"]["mode"] = "structured_answer"
    data["vlm"]["roles"]["scorer"]["output"]["format"] = "json_schema"  # the role schema's rule for this mode


def settings_for(
    root: Path, backend: str, url: str | None, tweak: Callable[[dict[str, Any]], None] | None = None
) -> VlmSettings:
    if backend != "main":
        write_key(root, DUMMY_KEYS[backend], KEY)
    profile = make_profile(
        root,
        urls={backend: url} if url else None,
        scorer=backend,
        budgets={backend: 100},
        tweak=tweak,
    )
    return VlmSettings.from_config(profile, root, ("scorer",))


@contextmanager
def client_for(settings: VlmSettings, store: Storage) -> Iterator[VlmClient]:
    sleeps: list[float] = []
    with VlmClient(settings, store, sleep=sleeps.append) as client:
        yield client


def req(i: int = 0) -> VlmRequest:
    return VlmRequest(
        request_id=f"r{i}", role="scorer", prompt_text="Which option?", image=IMG, answer_letters=LETTERS
    )


def build_body(root: Path, settings: VlmSettings, *, structured: bool = True) -> dict[str, Any]:
    role = settings.roles["scorer"]
    backend = settings.backends[role.backend]
    schema, _ = load_schema(root, role.output["schema_id"], profile_path="test")
    # The scorer sends an image, so these settings are present (T-023 F1); narrow the Optional types for mypy.
    assert settings.image_resample is not None and settings.max_image_pixels is not None
    assert backend.accepted_image_formats is not None
    prepared = prepare_image(
        IMG,
        max_side=settings.image_max_side,
        resample=settings.image_resample,
        max_image_pixels=settings.max_image_pixels,
        fmt=role.image.format if role.image else "jpeg",
        jpeg_quality=90,
        accepted=frozenset(backend.accepted_image_formats),
    )
    inp = BuildInput(
        backend=backend,
        role=role,
        image=prepared,
        image_path=None,
        prompt_text="Which option?",
        effective_mode="structured_answer" if structured else role.mode,
        max_tokens=backend.structured_max_tokens,
        logprobs_requested=False,
        output_format="json_schema" if structured else "none",
        schema=schema if structured else None,
        schema_name=role.output["schema_id"],
        dropped={},
    )
    return get_adapter(backend.provider).build(inp).body


def all_keys(node: Any) -> set[str]:
    """Every key of a JSON document at any depth (a superset of the schema keywords)."""
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in all_keys(v)}
    if isinstance(node, list):
        return {k for v in node for k in all_keys(v)}
    return set()


# ---- the built request is the documented one ------------------------------------------------------------------------------


def test_the_haiku_request_of_the_example_has_no_sampling_field_and_no_unsupported_schema_keyword(
    root: Path,
) -> None:
    body = build_body(root, settings_for(root, "cloud_claude", None, claude_example))
    assert not set(SAMPLING_KEYS) & all_keys(body)
    assert body["thinking"] == {"type": "disabled"} and body["model"] == "claude-haiku-5-5"
    schema = body["output_config"]["format"]["schema"]
    assert not CLAUDE_KEYWORDS & all_keys(
        schema
    )  # no `$comment`, `minimum`, `maximum`, `$schema`, `$id`, `title`
    # what the grammar can take is still there
    assert schema["type"] == "object" and schema["additionalProperties"] is False
    assert schema["required"] == ["choice", "confidence"]
    assert schema["properties"]["choice"]["enum"] == ["A", "B", "C", "D"]
    assert schema["properties"]["confidence"]["required"] == ["A", "B", "C", "D"]
    assert set(schema["properties"]["confidence"]["properties"]) == {"A", "B", "C", "D"}


def test_the_ranges_the_wire_schema_lost_are_still_enforced_locally(root: Path) -> None:
    schema, _ = load_schema(root, "structured_answer.v0", profile_path="test")
    confidence = {"A": 0.1, "B": 0.1, "C": 0.7, "D": 0.1}
    validate_against({"choice": "C", "confidence": confidence}, schema)
    for bad in (1.5, -0.1):
        doc = {"choice": "C", "confidence": {**confidence, "A": bad}}
        with pytest.raises(SchemaInvalid):
            validate_against(doc, schema)


def test_the_gemini_request_keeps_its_ranges_and_drops_only_the_annotations(root: Path) -> None:
    body = build_body(root, settings_for(root, "cloud_gemini", None, gemini_example))
    gen = body["generationConfig"]
    assert not set(SAMPLING_KEYS) & set(gen) and "responseLogprobs" not in gen
    assert gen["responseMimeType"] == "application/json"
    schema = gen["responseJsonSchema"]
    assert not GEMINI_KEYWORDS & all_keys(schema)
    a = schema["properties"]["confidence"]["properties"]["A"]
    assert (a["minimum"], a["maximum"]) == (
        0,
        1,
    )  # a constraint keyword is never stripped without a documented reason
    assert "title" in schema  # listed as supported on the Gemini page, so it stays


def test_the_local_openai_compatible_request_of_the_dev_example_is_unchanged(root: Path) -> None:
    """The local path: `main` keeps every sampling field, the full schema and no `reason_detail`-style change."""
    settings = settings_for(root, "main", None)
    full, _ = load_schema(root, "structured_answer.v0", profile_path="test")
    body = build_body(root, settings)
    assert settings.backends["main"].sampling_fields == (
        "temperature",
        "top_p",
        "top_k",
        "min_p",
        "presence_penalty",
        "frequency_penalty",
        "repetition_penalty",
        "seed",
        "stop",
    )
    assert body["temperature"] == 0.0 and body["top_p"] == 1.0 and body["top_k"] == 0
    assert body["min_p"] == 0.0 and body["seed"] == 0 and "stop" not in body
    assert (
        body["response_format"]["json_schema"]["schema"] == full
    )  # byte-for-byte the contract file's schema


def test_the_profile_check_refuses_a_sampling_value_a_backend_does_not_take(root: Path) -> None:
    """The profile rule `role_sampling_allowed` (`python -m curation.profile`), before any client is built; null is
    a value the role schema accepts for every sampling key except `stop` (an empty list)."""
    from profile_helpers import problems_of, ready_data, text_of

    data = copy.deepcopy(ready_data(root))
    data["vlm"]["backends"]["cloud_claude"]["sampling_fields"] = ["stop"]
    data["vlm"]["roles"]["scorer"]["backend"] = "cloud_claude"
    text = text_of(problems_of(root, data))
    assert "vlm.roles.scorer.sampling.temperature" in text and "does not take temperature" in text
    claude_example(data)
    assert problems_of(root, data) == []


@pytest.mark.parametrize("bad", [["cloud_claude"], {"name": "cloud_claude"}, 7])
def test_the_profile_check_reports_a_non_text_role_backend_without_crashing(root: Path, bad: object) -> None:
    """A role `backend` that is not text is a finding, never a `TypeError` out of the sampling rule (T-ANTHFIX F1)."""
    from profile_helpers import problems_of, ready_data, text_of

    data = copy.deepcopy(ready_data(root))
    data["vlm"]["roles"]["scorer"]["backend"] = bad
    text = text_of(problems_of(root, data))
    assert "vlm.roles.scorer.backend" in text


# ---- wire_schema ----------------------------------------------------------------------------------------------------------


def test_wire_schema_removes_a_keyword_at_every_node_and_never_a_property_name() -> None:
    schema: dict[str, Any] = {
        "$comment": "doc",
        "type": "object",
        "properties": {
            "title": {"type": "string", "minLength": 1, "title": "a field that is named title"},
            "minimum": {"type": "number", "minimum": 0, "maximum": 1},
            "list": {"type": "array", "items": {"type": "integer", "multipleOf": 2}},
            "either": {"anyOf": [{"type": "number", "maximum": 3}, {"enum": ["maximum", "minimum"]}]},
        },
        "required": ["title", "minimum"],
        "additionalProperties": False,
        "$defs": {"d": {"type": "number", "exclusiveMinimum": 0}},
    }
    out = wire_schema(schema, CLAUDE_KEYWORDS)
    assert set(out["properties"]) == {"title", "minimum", "list", "either"}  # names survive
    assert out["required"] == ["title", "minimum"]
    assert out["properties"]["either"]["anyOf"][1] == {"enum": ["maximum", "minimum"]}  # values survive
    assert not (CLAUDE_KEYWORDS & all_keys({**out, "properties": {}}))  # outside the name maps
    assert out["properties"]["title"] == {"type": "string"}
    assert out["properties"]["minimum"] == {"type": "number"}
    assert out["properties"]["list"]["items"] == {"type": "integer"}
    assert out["$defs"]["d"] == {"type": "number"}
    assert (
        schema["$comment"] == "doc" and schema["properties"]["minimum"]["maximum"] == 1
    )  # the input is untouched


_names = st.text(alphabet="abcdefgh_", min_size=1, max_size=4) | st.sampled_from(sorted(CLAUDE_KEYWORDS))
_leaf = st.fixed_dictionaries({"type": st.sampled_from(["string", "number", "integer"])}) | st.just(
    {"enum": ["a"]}
)
_constraints = st.dictionaries(st.sampled_from(sorted(CLAUDE_KEYWORDS)), st.integers(0, 3), max_size=3)


def _node(children: st.SearchStrategy[Any]) -> st.SearchStrategy[Any]:
    obj = st.builds(
        lambda props, extra: {
            "type": "object",
            "properties": props,
            "required": sorted(props),
            "additionalProperties": False,
            **extra,
        },
        st.dictionaries(_names, children, max_size=3),
        _constraints,
    )
    return obj | st.builds(
        lambda item, extra: {"type": "array", "items": item, **extra}, children, _constraints
    )


_schemas = st.recursive(
    st.builds(lambda leaf, extra: {**leaf, **extra}, _leaf, _constraints), _node, max_leaves=8
)


def _walk(node: Any, unsupported: frozenset[str], names: list[str]) -> bool:
    """True when no schema node holds a listed keyword; collects every property name seen."""
    if not isinstance(node, dict):
        return True
    if unsupported & set(node):
        return False
    props = node.get("properties", {})
    names.extend(props)
    ok = all(_walk(sub, unsupported, names) for sub in props.values())
    return ok and _walk(node.get("items"), unsupported, names)


def _names_of(node: Any) -> list[str]:
    out: list[str] = []
    if isinstance(node, dict):
        for name, sub in node.get("properties", {}).items():
            out.append(name)
            out.extend(_names_of(sub))
        out.extend(_names_of(node.get("items")))
    return out


@given(_schemas)
def test_wire_schema_property_every_listed_keyword_goes_and_nothing_else(schema: Any) -> None:
    """Hypothesis (derandomized `ci` profile): no node keeps a listed keyword; every property name and every
    non-listed key survives; the input is not changed."""
    before = json.dumps(schema, sort_keys=True)
    out = wire_schema(schema, CLAUDE_KEYWORDS)
    assert _walk(out, CLAUDE_KEYWORDS, [])
    assert sorted(_names_of(out)) == sorted(_names_of(schema))
    assert json.dumps(schema, sort_keys=True) == before
    assert wire_schema(out, CLAUDE_KEYWORDS) == out  # idempotent
    assert wire_schema(schema, frozenset()) == schema  # an empty list changes nothing


# ---- what a rejection teaches is kept ------------------------------------------------------------------------------------


def anthropic_ok(_: Any) -> Reply:
    return Reply(200, anthropic_reply(STRUCTURED_OK))


def test_a_failed_first_request_keeps_its_drops_for_the_next_request(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(anthropic_ok)
    d.script.append(
        Reply(
            400,
            {
                "error": {
                    "type": "invalid_request_error",
                    "message": "temperature: Extra inputs are not permitted",
                }
            },
        )
    )
    d.script.append(Reply(400, {"error": {"type": "invalid_request_error", "message": "invalid request"}}))
    with client_for(settings_for(root, "cloud_claude", d.url), posix_store) as client:
        (first,) = client.run([req(0)])
        assert isinstance(first.error, ProviderRejected) and first.error.detail == "invalid request"
        assert (
            d.count == 2 and "temperature" in d.received[0].json and "temperature" not in d.received[1].json
        )
        (second,) = client.run([req(1)])  # a new run() probes again, but starts from what was learned
    assert second.error is None and second.attempts_sent == 1 and d.count == 3
    assert "temperature" not in d.received[2].json


def test_a_request_may_drop_more_fields_than_the_wire_has_left(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """Regression of row8b-route-2: the bound was tested against the shrinking wire map, so a 4th rejection ended the
    request with its body unread. Here four 400s in a row each name one field, and the 5th attempt is accepted."""
    d = make_double(anthropic_ok)
    for message in (
        "temperature: Extra inputs are not permitted",
        "top_p: Extra inputs are not permitted",
        "top_k: Extra inputs are not permitted",
        "output_config.format.schema: For 'object' type, property '$comment' is not supported",
    ):
        d.script.append(Reply(400, {"error": {"type": "invalid_request_error", "message": message}}))
    with client_for(settings_for(root, "cloud_claude", d.url), posix_store) as client:
        (out,) = client.run([req(0)])
    assert out.error is None and out.attempts_sent == 5 and d.count == 5
    last = d.received[4].json
    assert not set(SAMPLING_KEYS) & set(last) and "output_config" not in last


def test_the_wire_never_carries_a_sampling_field_when_the_example_is_used(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(anthropic_ok)
    with client_for(settings_for(root, "cloud_claude", d.url, claude_example), posix_store) as client:
        (out,) = client.run([req(0)])
    assert out.error is None and d.count == 1  # accepted on the first attempt: nothing to learn
    body = d.received[0].json
    assert not set(SAMPLING_KEYS) & all_keys(body) and not CLAUDE_KEYWORDS & all_keys(body["output_config"])
    assert KEY.encode() not in d.received[0].body


# ---- the stored reason ----------------------------------------------------------------------------------------------------


def final_400(root: Path, store: Storage, make_double: Callable[..., Double], message: str) -> Outcome:
    d = make_double(lambda r: Reply(400, {"error": {"type": "invalid_request_error", "message": message}}))
    with client_for(settings_for(root, "cloud_claude", d.url, claude_example), store) as client:
        (out,) = client.run([req(0)])
    assert d.count == 1
    return out


def test_a_final_400_keeps_the_provider_text_and_nothing_else(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    out = final_400(
        root, posix_store, make_double, "messages.0.content.0.image: Image does not match the media type"
    )
    assert isinstance(out.error, ProviderRejected)
    assert out.error.detail == "messages.0.content.0.image: Image does not match the media type"
    answer = result_of("k", out).answer
    assert answer is not None and answer.reason == "REQUEST_REJECTED"
    assert answer.reason_detail == out.error.detail


@pytest.mark.parametrize(
    "message",
    [
        f"invalid x-api-key {KEY}",  # the key echoed whole
        "x" * 150 + KEY + "y" * 100,  # the key echoed, straddling the cut
        "x" * (ERROR_TEXT_CHARS - 6) + KEY[:6],  # only the start of the key survives the cut
        "echo " + "A" * 10_000,  # request content echoed back
    ],
)
def test_a_stored_reason_never_holds_the_key_and_is_cut(
    root: Path, posix_store: Storage, make_double: Callable[..., Double], message: str
) -> None:
    out = final_400(root, posix_store, make_double, message)
    assert isinstance(out.error, ProviderRejected) and out.error.detail is not None
    answer = result_of("k", out).answer
    assert answer is not None and answer.reason_detail == out.error.detail
    assert KEY not in answer.reason_detail and KEY[:6] not in answer.reason_detail.replace("x", "")
    assert len(answer.reason_detail) <= ERROR_TEXT_CHARS
    assert KEY not in str(out.error)


def test_a_non_json_400_body_is_kept_as_cut_text(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(400, b"<html>" + b"z" * 5000 + b"</html>"))
    with client_for(settings_for(root, "cloud_claude", d.url, claude_example), posix_store) as client:
        (out,) = client.run([req(0)])
    assert isinstance(out.error, ProviderRejected) and out.error.detail is not None
    assert out.error.detail.startswith("<html>") and len(out.error.detail) == ERROR_TEXT_CHARS


def test_only_a_provider_rejection_stores_a_reason_detail() -> None:
    from curation.vlm import MalformedResponse

    answer = result_of("k", Outcome("r", None, MalformedResponse("the answer is not JSON"), 1)).answer
    assert answer is not None and answer.reason == "MALFORMED_RESPONSE" and answer.reason_detail is None


def test_the_other_provider_bodies_are_untouched_by_the_reason_column(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """A success of the local path and of Gemini carries no reason detail and the same shapes as before."""
    d = make_double(lambda r: Reply(200, openai_reply(FOUR)))
    settings = settings_for(root, "main", d.url)
    with client_for(settings, posix_store) as client:
        (out,) = client.run([req(0)])
    assert out.error is None and out.result is not None
    g = make_double(lambda r: Reply(200, gemini_reply("C", probs=FOUR)))
    with client_for(settings_for(root, "cloud_gemini", g.url), posix_store) as client:
        (out2,) = client.run([req(0)])
    assert out2.error is None and result_of("k", out2).answer is not None
    assert result_of("k", out2).answer.reason_detail is None  # type: ignore[union-attr]
