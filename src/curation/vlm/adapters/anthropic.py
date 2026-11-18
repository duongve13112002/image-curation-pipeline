"""`anthropic`: the Claude Messages API over HTTP (N127). No SDK is used.

Documented there: the image block, `stop_sequences`, `thinking`, `output_config`, the error shapes, and that a forced
tool is refused by the newer models (so structured output uses `output_config.format`, never a tool). API version
2026-10-21 removed `temperature`, `top_p` and `top_k` (a 400 on every model, N127): the profile's
`sampling_fields` for the backend lists what it takes and the loader refuses a role value outside it, so this adapter
never sends one by default. The answer schema goes out through `wire_schema` without the keywords the grammar cannot
take. The Messages API has no token logprobs as far as the page shows, so `supports_logprobs` is False and a
first-token role goes to the structured-answer fallback without spending a call to find out."""

from __future__ import annotations

import base64
from typing import Any

from ..errors import MalformedResponse
from ..images import PreparedImage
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

DEFAULT_BASE = (
    "https://api.anthropic.com"  # artifact-bound: the provider's public endpoint; base_urls overrides it
)
PATH = "/v1/messages"  # protocol-bound
MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})  # N127, documented
EFFORT_LEVELS = frozenset({"low", "medium", "high", "xhigh", "max"})  # N127: output_config.effort
REFUSAL_STOP = "refusal"  # assumption (N127: the response section was not reached)
NO_LOGPROBS = "the Messages API shows no token logprobs (N127)"
# artifact-bound: schema keywords the structured-output grammar cannot take (N127, documented: numerical and string
# constraints are "not supported", a 400 with details) plus the annotations that constrain nothing and that the page
# neither lists nor excludes (`$comment` was a 400 in run row8b-route-2, experiment). Ranges stay enforced locally.
UNSUPPORTED_SCHEMA_KEYWORDS = frozenset(
    {
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "$schema",
        "$id",
        "$comment",
        "title",
    }
)


def _image_block(image: PreparedImage) -> dict[str, Any]:
    """One base64 image content block (N127)."""
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": image.mime,
            "data": base64.b64encode(image.data).decode("ascii"),
        },
    }


class AnthropicAdapter:
    provider = "anthropic"
    supports_logprobs = False
    media_types: frozenset[str] | None = MEDIA_TYPES

    def endpoint(self, backend: BackendSettings, base_url: str | None) -> str:
        return (base_url or DEFAULT_BASE).rstrip("/") + PATH

    def auth(self, backend: BackendSettings) -> AuthScheme | None:
        return AuthScheme("x-api-key", "")

    def build(self, inp: BuildInput) -> BuiltRequest:
        backend, role = inp.backend, inp.role
        m = Mapper(inp.dropped)
        content: list[dict[str, Any]] = []
        if inp.image is not None:
            content.append(_image_block(inp.image))
        for (
            item
        ) in inp.images:  # T-CTXGEN: an `Image N:` text block before each image (N189, Anthropic advice)
            content.append({"type": "text", "text": item.label})
            content.append(_image_block(item.image))
        content.append({"type": "text", "text": inp.prompt_text})
        body: dict[str, Any] = {
            "model": backend.model_id,
            "messages": [{"role": "user", "content": content}],
        }
        if m.use("max_tokens", "max_tokens", required=True):
            body["max_tokens"] = inp.max_tokens
        map_sampling(
            m,
            role.sampling,
            body,
            {
                "temperature": "temperature",
                "top_p": "top_p",
                "top_k": "top_k",
                "min_p": None,
                "presence_penalty": None,
                "frequency_penalty": None,
                "repetition_penalty": None,
                "seed": None,
                "stop": "stop_sequences",
            },
            "not a field of the Messages API (N127)",
        )
        for name in ("enabled", "top_n", "mode", "answer_tokens_only"):
            if (
                inp.logprobs_requested and name == "enabled"
            ):  # one warning stands for the whole logprobs block
                m.unsupported("logprobs.enabled", NO_LOGPROBS)
            else:
                m.skip(f"logprobs.{name}")
        output_config: dict[str, Any] = {}
        self._reasoning(m, inp, body, output_config)
        self._output(m, inp, output_config)
        if output_config:
            body["output_config"] = output_config
        overridden = merge_extra_body(body, backend, m, fixed=(("model",), ("messages",)))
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

    def _reasoning(
        self, m: Mapper, inp: BuildInput, body: dict[str, Any], output_config: dict[str, Any]
    ) -> None:
        r = inp.role.reasoning
        mode, effort, budget = r["mode"], r["effort"], r["budget_tokens"]
        if mode == "off":
            # The off value depends on the model (N127: Haiku 5.5 takes `disabled`, Sonnet 5.5 `between_tools`, the
            # others cannot turn thinking off), so it is a profile body fragment, never typed here (choice B). It is
            # merged by `merge_extra_body` before `extra_body`; thinking off is never dropped.
            m.switch("reasoning.mode", thinking_off_wire(inp.backend))
        elif mode == "on":
            if m.use("reasoning.mode", "thinking"):
                if budget is not None and m.use(
                    "reasoning.budget_tokens", "budget_tokens", path=("thinking", "budget_tokens")
                ):
                    body["thinking"] = {"type": "enabled", "budget_tokens": budget}
                else:
                    body["thinking"] = {"type": "adaptive"}
        else:
            m.skip("reasoning.mode")  # auto: omitting `thinking` runs adaptive thinking (N127)
        if effort == EFFORT_DEFAULT:
            m.skip("reasoning.effort")
        elif mode == "off":
            m.unsupported("reasoning.effort", "ignored while thinking is off")
        elif effort not in EFFORT_LEVELS:
            m.unsupported("reasoning.effort", "not an output_config.effort level of the Messages API (N127)")
        elif m.use("reasoning.effort", "output_config.effort", path=("output_config", "effort")):
            output_config["effort"] = effort
        if budget is None:
            m.skip("reasoning.budget_tokens")
        elif not m.is_accounted("reasoning.budget_tokens"):
            m.unsupported(
                "reasoning.budget_tokens",
                "a thinking budget applies only while reasoning.mode is on and sent",
            )

    def _output(self, m: Mapper, inp: BuildInput, output_config: dict[str, Any]) -> None:
        fmt = inp.output_format
        if fmt == "none":
            m.skip("output.format")
            m.skip("output.strict")
            return
        if fmt == "json_object":
            m.unsupported(
                "output.format", "the Messages API has json_schema output only; no json_object mode (N127)"
            )
        else:
            assert inp.schema is not None
            if m.use("output.format", "output_config.format", path=("output_config", "format")):
                output_config["format"] = {
                    "type": "json_schema",
                    "schema": wire_schema(inp.schema, UNSUPPORTED_SCHEMA_KEYWORDS),
                }
        if inp.role.output["strict"]:
            m.unsupported(
                "output.strict", "no strict flag beside output_config.format in the page read (N127)"
            )
        else:
            m.skip("output.strict")

    def parse(self, doc: Any) -> ParsedResponse:
        if not isinstance(doc, dict):
            raise MalformedResponse("the answer is not a JSON object")
        blocks = doc.get("content")
        if not isinstance(blocks, list):
            raise MalformedResponse("the answer has no content blocks")
        text = "".join(
            b["text"]
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        )
        refused = doc.get("stop_reason") == REFUSAL_STOP
        usage = doc.get("usage")
        return ParsedResponse(
            text=text,
            refused=refused,
            refusal_reason=REFUSAL_STOP if refused else None,
            first_token=None,
            entries=None,
            usage=usage if isinstance(usage, dict) else None,
            # N127 (documented): `output_tokens` is the inclusive billing total, `thinking_tokens` a part of it
            tokens=TokenUsage(
                input=count_at(usage, "input_tokens"),
                output=count_at(usage, "output_tokens"),
                thinking=count_at(usage, "output_tokens_details", "thinking_tokens"),
            ),
        )
