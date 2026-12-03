"""F-067: thinking-off wire fragments have distinct probe identities."""

from types import SimpleNamespace
from typing import Any

from curation.vlm.client import VlmClient


def test_thinking_wire_changes_probe_shape() -> None:
    client = object.__new__(VlmClient)
    role: Any = SimpleNamespace(
        name="r",
        prompt_id="p",
        mode="score_first_token",
        max_tokens=1,
        image=None,
        sampling={},
        logprobs={},
        reasoning={},
        output={},
    )
    common = dict(
        provider="openai_generic",
        dialect="openai",
        model_id="m",
        model_revision="r",
        logprobs="probe",
        structured_max_tokens=10,
        sampling_fields=(),
        extra_body={},
        extra_headers={},
    )
    a: Any = SimpleNamespace(**common, thinking_off_wire={"reasoning_effort": "none"})
    b: Any = SimpleNamespace(**common, thinking_off_wire={"thinking": {"type": "disabled"}})
    assert client._shape(role, a) != client._shape(role, b)
