"""`gemini`: the Gemini `generateContent` API over HTTP (N128). No SDK is used; the key goes in a header, never in the
URL (`?key=`), so it cannot land in a log line or a proxy record.

Documented there: the URL pattern, `inlineData`, the generation fields (`topP`, `topK`, `maxOutputTokens`,
`stopSequences`, `seed`, `presencePenalty`, `frequencyPenalty`, `responseLogprobs`, `logprobs`, `responseMimeType`,
`responseJsonSchema`, `thinkingConfig`), `logprobsResult` and the finish and block reasons. NOT documented on the
page that was read, so each is an `assumption` with a test that says so: the auth header name, the error body,
whether the named model returns logprobs, which `thinkingConfig` field turns thinking off for it, and the exact
nesting of `topCandidates` (both nestings are read)."""

from __future__ import annotations

import base64
import re
from typing import Any

from ..errors import MalformedResponse, VlmConfigError
from ..images import PreparedImage
from ..scoring import valid_logprob
from ..settings import BackendSettings
from ..transport import AuthScheme
from ..types import TokenUsage
from .base import (
    EFFORT_DEFAULT,
    BuildInput,
    BuiltRequest,
    Mapper,
    ParsedResponse,
    count_at,
    map_sampling,
    merge_extra_body,
    merged_headers,
    thinking_off_wire,
    wire_schema,
)

DEFAULT_BASE = "https://generativelanguage.googleapis.com"  # artifact-bound; base_urls overrides it
MODEL_ID = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*"
)  # a model id sits in the URL path: no slash, colon or query
# protocol-bound (N128): reasons for which a candidate carries no answer because the provider declined
REFUSAL_FINISH = frozenset({"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY"})
THINKING_LEVELS = {"minimal": "MINIMAL", "low": "LOW", "medium": "MEDIUM", "high": "HIGH"}  # N128
# artifact-bound: annotation keywords of a JSON Schema document that constrain nothing and that the Gemini pages
# neither list as supported nor exclude (N128, assumption); a constraint keyword is never removed here (`minimum` and
# `maximum` are listed as supported there; `minLength` and the like are "stripped and ignored" by the API itself).
UNSUPPORTED_SCHEMA_KEYWORDS = frozenset({"$schema", "$id", "$comment"})


def _inline_part(image: PreparedImage) -> dict[str, Any]:
    """One `inlineData` part (N128)."""
    return {
        "inlineData": {
            "mimeType": image.mime,
            "data": base64.b64encode(image.data).decode("ascii"),
        }
    }


class GeminiAdapter:
    provider = "gemini"
    supports_logprobs = True  # the API has them; whether this model returns them is for the probe to find out
    media_types: frozenset[str] | None = None

    def endpoint(self, backend: BackendSettings, base_url: str | None) -> str:
        if not MODEL_ID.fullmatch(backend.model_id):
            raise VlmConfigError(
                f"vlm.backends.{backend.name}.model.id: {backend.model_id!r} is not usable in the Gemini URL path"
            )
        return (base_url or DEFAULT_BASE).rstrip("/") + f"/v1beta/models/{backend.model_id}:generateContent"

    def auth(self, backend: BackendSettings) -> AuthScheme | None:
        return AuthScheme("x-goog-api-key", "")  # assumption: the header name is not on the page read (N128)

    def build(self, inp: BuildInput) -> BuiltRequest:
        backend, role = inp.backend, inp.role
        m = Mapper(inp.dropped)
        parts: list[dict[str, Any]] = []
        if inp.image is not None:
            parts.append(_inline_part(inp.image))
        for item in inp.images:  # T-CTXGEN: label text part, then inline image part, in order (N198)
            parts.append({"text": item.label})
            parts.append(_inline_part(item.image))
        parts.append({"text": inp.prompt_text})
        gen: dict[str, Any] = {}
        if m.use(
            "max_tokens", "maxOutputTokens", required=True, path=("generationConfig", "maxOutputTokens")
        ):
            gen["maxOutputTokens"] = inp.max_tokens
        map_sampling(
            m,
            role.sampling,
            gen,
            {
                "temperature": "temperature",
                "top_p": "topP",
                "top_k": "topK",
                "min_p": None,
                "presence_penalty": "presencePenalty",
                "frequency_penalty": "frequencyPenalty",
                "repetition_penalty": None,
                "seed": "seed",
                "stop": "stopSequences",
            },
            "not a generationConfig field of the Gemini API (N128)",
            prefix=("generationConfig",),
        )
        self._logprobs(m, inp, gen)
        self._reasoning(m, inp, gen)
        self._output(m, inp, gen)
        body: dict[str, Any] = {"contents": [{"role": "user", "parts": parts}], "generationConfig": gen}
        overridden = merge_extra_body(body, backend, m, fixed=(("contents",),))
        m.finish()
        headers = merged_headers({"content-type": "application/json"}, backend, overridden)
        return BuiltRequest(
            body=body,
            headers=headers,
            wire_to_field=m.wire,
            required_fields=frozenset(m.required),
            dropped=m.dropped,
            auth=self.auth(backend),
            overridden=overridden,
        )

    def _logprobs(self, m: Mapper, inp: BuildInput, gen: dict[str, Any]) -> None:
        lp = inp.role.logprobs
        if not inp.logprobs_requested:
            for name in ("enabled", "top_n", "mode", "answer_tokens_only"):
                m.skip(f"logprobs.{name}")
            return
        if m.use("logprobs.enabled", "responseLogprobs", path=("generationConfig", "responseLogprobs")):
            gen["responseLogprobs"] = True
        if lp["top_n"] > 0:
            if m.use("logprobs.top_n", "logprobs", path=("generationConfig", "logprobs")):
                gen["logprobs"] = lp["top_n"]
        else:
            m.skip("logprobs.top_n")
        if lp["mode"] == "processed":
            m.unsupported("logprobs.mode", "no processed-logprobs switch in the Gemini API (N128)")
        else:
            m.skip("logprobs.mode")
        if lp["answer_tokens_only"]:
            m.unsupported(
                "logprobs.answer_tokens_only", "no restriction to answer tokens in the Gemini API (N128)"
            )
        else:
            m.skip("logprobs.answer_tokens_only")

    def _reasoning(self, m: Mapper, inp: BuildInput, gen: dict[str, Any]) -> None:
        r = inp.role.reasoning
        mode, effort, budget = r["mode"], r["effort"], r["budget_tokens"]
        thinking: dict[str, Any] = {}
        if mode == "off":
            # which `thinkingConfig` field turns thinking off depends on the model (N128 does not document it per
            # model), so the fragment is a profile value, never typed here (choice B, generalised: N-3). It is merged
            # by `merge_extra_body`; thinking off is never dropped.
            m.switch("reasoning.mode", thinking_off_wire(inp.backend))
        elif mode == "on":
            m.unsupported(
                "reasoning.mode",
                "no explicit switch for turning thinking on; the model's default applies (N128)",
            )
        else:
            m.skip("reasoning.mode")
        if effort == EFFORT_DEFAULT:
            m.skip("reasoning.effort")
        elif mode == "off":
            m.unsupported("reasoning.effort", "ignored while thinking is off")
        elif effort not in THINKING_LEVELS:
            m.unsupported("reasoning.effort", "not a thinkingLevel of the Gemini API (N128)")
        elif budget is not None:
            m.unsupported("reasoning.effort", "a thinking budget is given; the API takes a level or a budget")
        elif m.use(
            "reasoning.effort", "thinkingLevel", path=("generationConfig", "thinkingConfig", "thinkingLevel")
        ):
            thinking["thinkingLevel"] = THINKING_LEVELS[effort]
        if budget is None:
            m.skip("reasoning.budget_tokens")
        elif mode == "off":
            m.unsupported(
                "reasoning.budget_tokens", "a thinking budget applies only while reasoning.mode is not off"
            )
        elif m.use(
            "reasoning.budget_tokens",
            "thinkingBudget",
            path=("generationConfig", "thinkingConfig", "thinkingBudget"),
        ):
            thinking["thinkingBudget"] = budget
        if thinking:
            gen["thinkingConfig"] = thinking

    def _output(self, m: Mapper, inp: BuildInput, gen: dict[str, Any]) -> None:
        fmt = inp.output_format
        if fmt == "none":
            m.skip("output.format")
            m.skip("output.strict")
            return
        if m.use("output.format", "responseMimeType", path=("generationConfig", "responseMimeType")):
            gen["responseMimeType"] = "application/json"
            if fmt == "json_schema":
                assert inp.schema is not None
                gen["responseJsonSchema"] = wire_schema(inp.schema, UNSUPPORTED_SCHEMA_KEYWORDS)
        if inp.role.output["strict"]:
            m.unsupported("output.strict", "no strict flag in the Gemini API (N128)")
        else:
            m.skip("output.strict")

    def parse(self, doc: Any) -> ParsedResponse:
        if not isinstance(doc, dict):
            raise MalformedResponse("the answer is not a JSON object")
        feedback = doc.get("promptFeedback")
        block = feedback.get("blockReason") if isinstance(feedback, dict) else None
        usage = doc.get("usageMetadata")
        candidates = doc.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            if block:
                return ParsedResponse(
                    None,
                    True,
                    _reason(block),
                    None,
                    None,
                    usage if isinstance(usage, dict) else None,
                    _tokens(usage),
                )
            raise MalformedResponse("the answer has no candidates")
        cand = candidates[0]
        if not isinstance(cand, dict):
            raise MalformedResponse("the first candidate is not an object")
        text = _candidate_text(cand)
        finish = cand.get("finishReason")
        # a provider value is type-checked before it is used as a key or compared: `finishReason` may be any JSON
        # type in a malformed answer (an unhashable list raised `TypeError` here: P2-2)
        declined = isinstance(finish, str) and finish in REFUSAL_FINISH and not text
        refused = bool(block) or declined
        reason = _reason(block) if block else (finish if declined and isinstance(finish, str) else None)
        first, entries = _first_token(cand.get("logprobsResult"))
        return ParsedResponse(
            text=text,
            refused=refused,
            refusal_reason=reason,
            first_token=first,
            entries=entries,
            usage=usage if isinstance(usage, dict) else None,
            tokens=_tokens(usage),
        )


def _tokens(usage: Any) -> TokenUsage:
    """N128 (documented): `candidatesTokenCount` counts the answer only; the thoughts are `thoughtsTokenCount`, and the
    total adds the two, so `output` here does not include `thinking` (unlike Anthropic and OpenAI-style)."""
    return TokenUsage(
        input=count_at(usage, "promptTokenCount"),
        output=count_at(usage, "candidatesTokenCount"),
        thinking=count_at(usage, "thoughtsTokenCount"),
    )


def _reason(block: Any) -> str:
    """The block reason as text: a string as given, any other JSON value only by its type (no provider data)."""
    return block if isinstance(block, str) else f"a {type(block).__name__} block reason"


def _candidate_text(cand: dict[str, Any]) -> str | None:
    content = cand.get("content")
    if content is None:
        return None
    parts = content.get("parts") if isinstance(content, dict) else None
    if parts is None:
        return None
    if not isinstance(parts, list):
        raise MalformedResponse("the candidate parts are not a list")
    return "".join(
        p["text"]
        for p in parts
        if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")
    )


def _entry(item: Any) -> tuple[str, float]:
    if not isinstance(item, dict):
        raise MalformedResponse("a logprob entry is not an object")
    token, lp = item.get("token"), item.get("logProbability")
    if not isinstance(token, str) or not valid_logprob(lp):
        raise MalformedResponse("a logprob entry has no valid token and logProbability")
    return token, float(lp)


def _first_token(result: Any) -> tuple[str | None, tuple[tuple[str, float], ...] | None]:
    if result is None:
        return None, None
    if not isinstance(result, dict):
        raise MalformedResponse("`logprobsResult` is not an object")
    chosen, top = result.get("chosenCandidates"), result.get("topCandidates")
    entries: list[tuple[str, float]] = []
    first_token: str | None = None
    if isinstance(chosen, list) and chosen:
        first_token, lp = _entry(chosen[0])
        entries.append((first_token, lp))
    if isinstance(top, list) and top:
        step = top[0]
        # assumption (N128): one nesting is `topCandidates[step].candidates[]`, the other a flat list of entries
        items = step.get("candidates") if isinstance(step, dict) and "candidates" in step else top
        if not isinstance(items, list):
            raise MalformedResponse("`topCandidates` has an unexpected shape")
        entries.extend(_entry(i) for i in items)
    if not entries:
        return None, None
    if first_token is None:
        first_token = entries[0][0]
    return first_token, tuple(entries)
