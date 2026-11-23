"""Experiment-local Anthropic Messages route of the judge (T-QJCLOUD; N200, N127, N172, N198).

The pipeline adapter (`curation.vlm.adapters.anthropic`) sends one prompt string with the image first and no
`system` field, so it cannot carry the pinned upstream layout (N196): a top-level system prompt, then text, image,
text in one user turn. This module builds that request and reads the answer; the ledger, retries, journal and
resume stay in `qjudger_client.py` and `judge_pilot.py`. Nothing here sends a request or reads a key: the key reaches
the HTTP transport only through `AUTH` (`transport.py`), so no structure returned here can hold it."""

from __future__ import annotations

import base64
import copy
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from curation.vlm.adapters.anthropic import MEDIA_TYPES, PATH, AnthropicAdapter
from curation.vlm.client import TRANSIENT_STATUSES as TRANSIENT_STATUSES  # re-exported: one retry set
from curation.vlm.settings import SECRET_HEADER_NAMES
from curation.vlm.transport import AuthScheme

from .qjudger import QJudgerSettings, parse_checklist, reduce_checklist

# protocol-bound (N127): the sampling keys of the profile, and the three that the Messages API still has
SAMPLING_KEYS = ("temperature", "top_k", "top_p", "repetition_penalty", "seed")
ANTHROPIC_SAMPLING = frozenset({"temperature", "top_k", "top_p"})
PROVIDERS = ("openai_chat", "anthropic")
IMAGE_MIME = {"png": "image/png", "jpeg": "image/jpeg"}  # protocol-bound (N172); both are in MEDIA_TYPES
AUTH = AuthScheme(
    "x-api-key", ""
)  # protocol-bound (N127): the key header; the key itself never leaves the transport
VERSION_HEADER = "anthropic-version"  # protocol-bound (N127): the name; the value is a profile value
THINKING_KEY = "thinking"  # protocol-bound (N127): the only body key `thinking_off_wire` may carry
SCORING_STOP = "end_turn"  # protocol-bound: the only stop reason whose text is a finished answer (F2)
USAGE_KEYS = ("input_tokens", "output_tokens")  # protocol-bound (N127): the billing counts that are journaled
_HEADER_TOKEN = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")  # RFC 9110 field-name token: no space, no control
_BUILT_HEADERS = frozenset(
    {"content-type", "content-length", "host"}
)  # set by the request, never by the profile
_ADAPTER = AnthropicAdapter()


def validate_route(profile: Mapping[str, Any]) -> None:
    """Refuse a judge profile whose route fields are inconsistent, before any ledger change or request."""
    provider = profile.get("provider")
    if provider not in PROVIDERS:
        raise ValueError("qjudger.provider is unsupported")
    fields = profile.get("sampling_fields")
    if (
        not isinstance(fields, list)
        or not all(isinstance(name, str) for name in fields)
        or len(set(fields)) != len(fields)
        or not set(fields) <= set(SAMPLING_KEYS)
    ):
        raise ValueError(
            f"qjudger.sampling_fields must be a list of distinct names from {list(SAMPLING_KEYS)}"
        )
    for key in SAMPLING_KEYS:
        if (key in fields) == (profile.get(key) is None):
            raise ValueError(
                f"qjudger.{key} must be set exactly when it is listed in qjudger.sampling_fields"
            )
    headers, fragment = profile.get("extra_headers"), profile.get("thinking_off_wire")
    if provider == "openai_chat":
        if set(fields) != set(SAMPLING_KEYS):
            raise ValueError("qjudger.sampling_fields must list all five keys on openai_chat")
        if fragment is not None or headers != {}:
            raise ValueError(
                "qjudger.thinking_off_wire and extra_headers apply only to the anthropic provider"
            )
        return
    if not set(fields) <= ANTHROPIC_SAMPLING:
        raise ValueError("qjudger.sampling_fields: the Messages API has no repetition_penalty or seed (N127)")
    names = _checked_headers(headers)
    if VERSION_HEADER not in names:
        raise ValueError(f"qjudger.extra_headers must carry {VERSION_HEADER}")
    if (
        not isinstance(fragment, dict)
        or set(fragment) != {THINKING_KEY}
        or not isinstance(fragment[THINKING_KEY], dict)
    ):
        raise ValueError(f"qjudger.thinking_off_wire must be exactly one {THINKING_KEY} object")
    try:
        json.dumps(fragment, allow_nan=False)
    except (TypeError, ValueError):
        raise ValueError("qjudger.thinking_off_wire must be plain JSON") from None
    url = urlsplit(str(profile.get("endpoint")))
    if url.path not in ("", "/") or url.query or url.fragment:
        raise ValueError(
            "qjudger.endpoint must be a base URL without a path; the code appends the protocol path"
        )
    if IMAGE_MIME.get(str(profile.get("image_format"))) not in MEDIA_TYPES:
        raise ValueError("qjudger.image_format has no Messages API media type")


def _checked_headers(headers: Any) -> set[str]:
    if not isinstance(headers, dict):
        raise ValueError("qjudger.extra_headers must be a map of text to text")
    names: set[str] = set()
    for name, value in headers.items():
        if not isinstance(name, str) or _HEADER_TOKEN.fullmatch(name) is None:
            raise ValueError(f"qjudger.extra_headers: {name!r} is not a header name")
        lower = name.lower()
        if lower in SECRET_HEADER_NAMES:
            raise ValueError(
                f"qjudger.extra_headers: {name!r} carries a credential; the key comes from key_file"
            )
        if lower in _BUILT_HEADERS:
            raise ValueError(f"qjudger.extra_headers: {name!r} is set by the request")
        if lower in names:
            raise ValueError(f"qjudger.extra_headers: {name!r} appears twice")
        if (
            not isinstance(value, str)
            or not value
            or value != value.strip()
            or value in {"deploy_required", "pin_required"}
            or any(ord(c) < 0x20 or ord(c) == 0x7F or ord(c) > 0xFF for c in value)  # HTTP/1.1 sends latin-1
        ):
            raise ValueError(f"qjudger.extra_headers: the value of {name!r} is not a plain header value")
        names.add(lower)
    return names


@dataclass(frozen=True)
class CloudRequest:
    url: str
    headers: dict[str, str]  # never holds the key
    body: bytes


def build_request(
    profile: Mapping[str, Any], system: str, before: str, after: str, image: bytes
) -> CloudRequest:
    """The upstream layout as a Messages body: `system` on top, one user turn of text, image, text (N196, N198)."""
    body: dict[str, Any] = {
        "model": profile["model"],
        "max_tokens": profile["max_tokens"],
        "system": system,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": before},
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": IMAGE_MIME[profile["image_format"]],
                            "data": base64.b64encode(image).decode("ascii"),
                        },
                    },
                    {"type": "text", "text": after},
                ],
            }
        ],
    }
    for key in profile["sampling_fields"]:
        body[key] = profile[key]
    body.update(copy.deepcopy(profile["thinking_off_wire"]))
    return CloudRequest(
        profile["endpoint"].rstrip("/") + PATH,
        {"content-type": "application/json", **profile["extra_headers"]},
        json.dumps(body, ensure_ascii=False, allow_nan=False).encode(),
    )


@dataclass(frozen=True)
class CloudAnswer:
    text: str | None
    stop_reason: str | None
    usage: dict[str, int] | None
    # The body as text, kept only when no non-empty assistant text could be read from it (the paid answer stays inspectable);
    # its size is bounded by the transport's response limit, not by a new one.
    body_text: str | None = None


def body_as_text(body: bytes) -> str:
    return body.decode("utf-8", errors="replace")


def parse_response(body: bytes) -> CloudAnswer:
    """Read a 200 answer. It never raises: the call was paid for, so a body of any shape is an outcome (F1)."""
    try:
        doc = json.loads(body)
    except (ValueError, RecursionError):
        return CloudAnswer(None, None, None, body_as_text(body))
    stop = doc.get("stop_reason") if isinstance(doc, dict) else None
    usage = doc.get("usage") if isinstance(doc, dict) else None
    counts = (
        {key: usage[key] for key in USAGE_KEYS}
        if isinstance(usage, dict)
        and all(type(usage.get(key)) is int and usage[key] >= 0 for key in USAGE_KEYS)
        else None
    )
    try:
        text: str | None = _ADAPTER.parse(doc).text
    except Exception:  # noqa: BLE001 - a paid answer is never lost to a parser failure, whatever its type
        text = None
    # T-RESID: an empty text (no blocks, an empty text block, only non-text blocks such as `tool_use`) is no assistant text
    # either, so the paid body stays inspectable there too
    return CloudAnswer(
        text, stop if isinstance(stop, str) else None, counts, None if text else body_as_text(body)
    )


def score_answer(answer: CloudAnswer, settings: QJudgerSettings) -> tuple[float | None, bool, str | None]:
    """(score, parse_failed, checklist JSON). Only a finished turn (`end_turn`) may score (F2)."""
    if answer.stop_reason != SCORING_STOP or answer.text is None:
        return None, True, None
    try:
        parsed = parse_checklist(answer.text)
        if parsed is None:
            return None, True, None
        return (
            reduce_checklist(parsed, settings),
            False,
            json.dumps(parsed, ensure_ascii=False, sort_keys=True),
        )
    except Exception:  # noqa: BLE001 - the answer is paid for: any reduction failure is a counted parse failure
        return None, True, None
