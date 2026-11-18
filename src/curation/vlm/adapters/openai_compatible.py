"""`openai_compatible`: the user's backend or `llama-server`, in OpenAI Chat Completions style (N055, N057, N129).

The request field names differ between engines (contracts/vlm-request.md, Engine mapping), so the profile names the
engine's `dialect`: `llama_server`, `vllm` or `openai_generic`. Image first, then the text (the first-token scorer
reads the logprobs of the answer after the image, N019)."""

from __future__ import annotations

import base64
from pathlib import PurePath
from typing import Any

from ..errors import ImageTransportUnsupported, MalformedResponse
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
    json_text_parts,
    map_sampling,
    merge_extra_body,
    merged_headers,
    schema_wire_name,
    thinking_off_wire,
)

PATH = "/chat/completions"  # protocol-bound: the Chat Completions route under the configured base URL
# protocol-bound: the wire name each engine uses for each sampling field (None: the engine has no such field)
SAMPLING_WIRES: dict[str, dict[str, str | None]] = {
    "llama_server": {
        "temperature": "temperature",
        "top_p": "top_p",
        "top_k": "top_k",
        "min_p": "min_p",
        "presence_penalty": "presence_penalty",
        "frequency_penalty": "frequency_penalty",
        "repetition_penalty": "repeat_penalty",
        "seed": "seed",
        "stop": "stop",
    },
    "vllm": {
        "temperature": "temperature",
        "top_p": "top_p",
        "top_k": "top_k",
        "min_p": "min_p",
        "presence_penalty": "presence_penalty",
        "frequency_penalty": "frequency_penalty",
        "repetition_penalty": "repetition_penalty",
        "seed": "seed",
        "stop": "stop",
    },
    "openai_generic": {
        "temperature": "temperature",
        "top_p": "top_p",
        "top_k": None,
        "min_p": None,
        "presence_penalty": "presence_penalty",
        "frequency_penalty": "frequency_penalty",
        "repetition_penalty": None,
        "seed": "seed",
        "stop": "stop",
    },
}
VLLM_EFFORTS = frozenset({"low", "medium", "high"})  # N057: vLLM accepts only these three


class OpenAICompatibleAdapter:
    provider = "openai_compatible"
    supports_logprobs = (
        True  # the API form has them; whether this engine returns them is what the probe finds out
    )
    media_types: frozenset[str] | None = None

    def endpoint(self, backend: BackendSettings, base_url: str | None) -> str:
        assert base_url is not None
        return base_url.rstrip("/") + PATH

    def auth(self, backend: BackendSettings) -> AuthScheme | None:
        return AuthScheme("authorization", "Bearer ") if backend.api_key_file is not None else None

    def build(self, inp: BuildInput) -> BuiltRequest:
        backend, role = inp.backend, inp.role
        dialect = backend.dialect or "openai_generic"
        m = Mapper(inp.dropped)
        body: dict[str, Any] = {"model": backend.model_id, "messages": [self._message(inp)]}
        if m.use("max_tokens", "max_tokens", required=True):
            body["max_tokens"] = inp.max_tokens
        map_sampling(
            m,
            role.sampling,
            body,
            SAMPLING_WIRES[dialect],
            f"not a request field of the {dialect} dialect (send it through extra_body if the engine reads it)",
        )
        self._logprobs(m, inp, body, dialect)
        self._reasoning(m, inp, body, dialect)
        self._output(m, inp, body)
        # merged last (contracts/vlm-request.md rule 2), key by key: an extra key never removes a built one
        overridden = merge_extra_body(body, backend, m, fixed=(("model",), ("messages",)))
        m.finish()
        headers = merged_headers(
            {"content-type": "application/json", "accept": "application/json"}, backend, overridden
        )
        return BuiltRequest(
            body=body,
            headers=headers,
            wire_to_field=m.wire,
            required_fields=frozenset(m.required),
            dropped=m.dropped,
            auth=self.auth(backend),
            overridden=overridden,
        )

    # ---- pieces ----------------------------------------------------------------------------------------------
    def _message(self, inp: BuildInput) -> dict[str, Any]:
        parts: list[dict[str, Any]] = []
        if inp.image is not None:
            parts.append(self._image_part(inp, inp.image, inp.image_path))
        for item in inp.images:  # T-CTXGEN: label, then image, in order (N189: one image_url part per image)
            parts.append({"type": "text", "text": item.label})
            parts.append(self._image_part(inp, item.image, item.path))
        parts.append({"type": "text", "text": inp.prompt_text})
        return {"role": "user", "content": parts}

    @staticmethod
    def _image_part(inp: BuildInput, image: PreparedImage, path: str | None) -> dict[str, Any]:
        assert inp.role.image is not None
        if inp.role.image.transport == "file_url":
            if image.resized or path is None or not PurePath(path).is_absolute():
                raise ImageTransportUnsupported(
                    f"vlm.roles.{inp.role.name}.image.transport is file_url, which sends the path of the "
                    "original file; it cannot carry a resized copy or a request without an absolute image_path"
                )
            url = PurePath(path).as_uri()
        else:
            url = f"data:{image.mime};base64,{base64.b64encode(image.data).decode('ascii')}"
        return {"type": "image_url", "image_url": {"url": url}}

    def _logprobs(self, m: Mapper, inp: BuildInput, body: dict[str, Any], dialect: str) -> None:
        lp = inp.role.logprobs
        if not inp.logprobs_requested:
            for name in ("enabled", "top_n", "mode", "answer_tokens_only"):
                m.skip(f"logprobs.{name}")
            return
        if m.use("logprobs.enabled", "logprobs"):
            body["logprobs"] = True
        if lp["top_n"] > 0:
            if m.use("logprobs.top_n", "top_logprobs"):
                body["top_logprobs"] = lp["top_n"]
        else:
            m.skip("logprobs.top_n")
        if lp["mode"] == "processed":
            if dialect == "llama_server":
                if m.use("logprobs.mode", "post_sampling_probs"):
                    body["post_sampling_probs"] = True
            else:
                m.unsupported(
                    "logprobs.mode", f"no per-request form of processed logprobs on the {dialect} dialect"
                )
        else:
            m.skip("logprobs.mode")  # raw is every engine's default (N055, N017)
        if lp["answer_tokens_only"]:
            m.unsupported(
                "logprobs.answer_tokens_only",
                "no restriction to the answer letters without token ids (vLLM needs allowed_token_ids in "
                "extra_body; llama-server has none, and logit_bias would change the probabilities)",
            )
        else:
            m.skip("logprobs.answer_tokens_only")

    def _reasoning(self, m: Mapper, inp: BuildInput, body: dict[str, Any], dialect: str) -> None:
        r = inp.role.reasoning
        mode, effort, budget = r["mode"], r["effort"], r["budget_tokens"]
        if mode == "auto":
            m.skip("reasoning.mode")
        elif dialect in ("llama_server", "vllm"):
            # the template's own switch key (a profile value) and a boolean: the form N129 documents for
            # `chat_template_kwargs`. Only that key is protected, not the other template arguments.
            key = r["template_kwargs_key"]
            if m.use(
                "reasoning.mode",
                "chat_template_kwargs",
                required=mode == "off",
                path=("chat_template_kwargs", key),
            ):
                body["chat_template_kwargs"] = {key: mode == "on"}
        elif mode == "off":
            # a generic OpenAI-style provider: how reasoning is turned off depends on the model and the provider
            # (N129: the reference page was not readable), so the fragment is a profile value (N-3)
            m.switch("reasoning.mode", thinking_off_wire(inp.backend))
        else:  # "on": the generic form has no switch for it (an effort level is sent below when given)
            m.unsupported(
                "reasoning.mode",
                "no switch for turning reasoning on in this dialect; the engine's default applies",
            )
        if effort == EFFORT_DEFAULT:
            m.skip("reasoning.effort")
        elif mode == "off" and dialect == "openai_generic":
            m.unsupported("reasoning.effort", "ignored while reasoning is off")
        elif dialect == "vllm" and effort not in VLLM_EFFORTS:
            m.unsupported("reasoning.effort", "vLLM accepts reasoning_effort low, medium or high only (N057)")
        elif m.use("reasoning.effort", "reasoning_effort"):
            body["reasoning_effort"] = effort
        if budget is None:
            m.skip("reasoning.budget_tokens")
        else:
            m.unsupported(
                "reasoning.budget_tokens", "no per-request thinking budget on this engine (server flag)"
            )

    def _output(self, m: Mapper, inp: BuildInput, body: dict[str, Any]) -> None:
        fmt = inp.output_format
        if fmt == "none":
            m.skip("output.format")
            m.skip("output.strict")
        elif fmt == "json_object":
            if m.use("output.format", "response_format"):
                body["response_format"] = {"type": "json_object"}
            m.skip("output.strict")
        else:
            assert inp.schema is not None and inp.schema_name is not None
            if m.use("output.format", "response_format"):
                spec: dict[str, Any] = {"name": schema_wire_name(inp.schema_name), "schema": dict(inp.schema)}
                if not inp.role.output["strict"]:
                    m.skip("output.strict")
                elif m.use("output.strict", "strict", path=("response_format", "json_schema", "strict")):
                    spec["strict"] = True
                body["response_format"] = {"type": "json_schema", "json_schema": spec}
            elif inp.role.output["strict"]:  # strict rides on response_format: dropped with it, and said so
                m.unsupported("output.strict", "output.format was dropped, and strict applies to it")
            else:
                m.skip("output.strict")

    # ---- response --------------------------------------------------------------------------------------------
    def parse(self, doc: Any) -> ParsedResponse:
        if not isinstance(doc, dict):
            raise MalformedResponse("the answer is not a JSON object")
        choices = doc.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise MalformedResponse("the answer has no choices")
        choice = choices[0]
        message = choice.get("message")
        if not isinstance(message, dict):
            raise MalformedResponse("the first choice has no message")
        text = json_text_parts(message.get("content"))
        refusal = message.get("refusal")
        refused = (isinstance(refusal, str) and bool(refusal)) or choice.get(
            "finish_reason"
        ) == "content_filter"
        reason = (
            "refusal" if isinstance(refusal, str) and refusal else ("content_filter" if refused else None)
        )
        first_token, entries = self._first_token(choice.get("logprobs"))
        usage = doc.get("usage")
        return ParsedResponse(
            text=text,
            refused=refused,
            refusal_reason=reason,
            first_token=first_token,
            entries=entries,
            usage=usage if isinstance(usage, dict) else None,
            # N185: `completion_tokens` includes the reasoning tokens; the details object is optional
            tokens=TokenUsage(
                input=count_at(usage, "prompt_tokens"),
                output=count_at(usage, "completion_tokens"),
                thinking=count_at(usage, "completion_tokens_details", "reasoning_tokens"),
            ),
        )

    @staticmethod
    def _first_token(lp: Any) -> tuple[str | None, tuple[tuple[str, float], ...] | None]:
        if lp is None:
            return None, None
        if not isinstance(lp, dict):
            raise MalformedResponse("`logprobs` is not an object")
        content = lp.get("content")
        if content is None or content == []:
            return None, None
        if not isinstance(content, list) or not isinstance(content[0], dict):
            raise MalformedResponse("`logprobs.content` is not a list of token records")
        first = content[0]
        token, logprob = first.get("token"), first.get("logprob")
        if not isinstance(token, str) or not valid_logprob(logprob):
            raise MalformedResponse("the first token record has no valid token and logprob")
        entries: list[tuple[str, float]] = [(token, float(logprob))]
        top = first.get("top_logprobs")
        if top is not None:
            if not isinstance(top, list):
                raise MalformedResponse("`top_logprobs` is not a list")
            for item in top:
                if not isinstance(item, dict):
                    raise MalformedResponse("a `top_logprobs` entry is not an object")
                t, lv = item.get("token"), item.get("logprob")
                if not isinstance(t, str) or not valid_logprob(lv):
                    raise MalformedResponse("a `top_logprobs` entry has no valid token and logprob")
                entries.append((t, float(lv)))
        return token, tuple(entries)
