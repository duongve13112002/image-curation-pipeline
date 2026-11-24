"""Reading a fitted artifact (a small JSON file the `fit` mode writes directly under the data root) and the body hash
both artifact formats carry (`router_calibrator.v0`, `vlm_calibration.v0`; contracts/schemas). Plain arrays only, never a
pickle: a file from the data root is data, not code."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from curation.storage import ObjectNotFound, Storage


def canonical(doc: Any) -> bytes:
    """The canonical JSON bytes the body hash is computed over (sorted keys, no spaces, UTF-8, no NaN)."""
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode(
        "utf-8"
    )


def body_sha256(doc: dict[str, Any]) -> str:
    """`sha256:<hex>` of the document without its own `sha256` member."""
    body = {k: v for k, v in doc.items() if k != "sha256"}
    return "sha256:" + hashlib.sha256(canonical(body)).hexdigest()


def _no_constant(name: str) -> Any:
    raise ValueError(f"the constant {name} is not allowed in an artifact")


def load_json(store: Storage, key: str, what: str, error: type[Exception]) -> dict[str, Any]:
    """The artifact at `key` as a mapping; a missing, unreadable or non-object file raises `error` naming `what`."""
    try:
        raw = store.backend.read(key)
    except ObjectNotFound:
        raise missing_artifact(key, what, error) from None
    return parse_json(raw, key, what, error)


def missing_artifact(key: str, what: str, error: type[Exception]) -> Exception:
    """The refusal for an artifact file that is not in the store (one message for every loader)."""
    return error(f"{what}: no file {key!r} under the data root; run the fit mode (it writes this file)")


def parse_json(raw: bytes, key: str, what: str, error: type[Exception]) -> dict[str, Any]:
    """The bytes of the artifact at `key`, already read, as a mapping (T-032 RR2-1: a caller that must also hash the
    bytes it parsed reads them once and passes them here)."""
    try:
        doc = json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise error(f"{what}: {key!r} is not valid JSON ({exc})") from None
    if not isinstance(doc, dict):
        raise error(f"{what}: {key!r} must hold a JSON object")
    return doc


def is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
