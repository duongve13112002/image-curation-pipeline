"""Which scoring mode(s) a role's answers will carry, decided before any answer exists (T-VLMKINDS fix round 2).

One rule, two callers: the client's initial plan (`VlmClient._initial_plan`) and the S7 start check (the calibration entry
each configured kind needs). The profile's role mode is what the user asks for; the mode of an answer is what the
provider and `vlm.backends.<n>.logprobs` allow. The ask_key keeps the role's configured mode (it is not computed here)."""

from __future__ import annotations

from .adapters import get_adapter
from .settings import LOGPROBS_SUPPORT, BackendSettings, RoleSettings
from .types import MODE_FIRST_TOKEN, MODE_STRUCTURED


def expected_answer_modes(
    role_mode: str, adapter_supports_logprobs: bool, backend_logprobs: str
) -> tuple[str, ...]:
    """The scoring modes the answers of a role can carry; the first is the mode the client starts with.

    - `generate` and `structured_answer` roles keep their mode (nothing is scored from logprobs);
    - a `score_first_token` role is answered in `structured_answer` when the provider's API has no token logprobs or the
      backend says `unsupported`; in `score_first_token` when the backend says `supported`; and in either of the two when
      the backend says `probe` (its first request finds out and the finding is stored)."""
    if backend_logprobs not in LOGPROBS_SUPPORT:
        raise ValueError(f"backend logprobs {backend_logprobs!r} is not one of {LOGPROBS_SUPPORT}")
    if role_mode != MODE_FIRST_TOKEN:
        return (role_mode,)
    if not adapter_supports_logprobs or backend_logprobs == "unsupported":
        return (MODE_STRUCTURED,)
    if backend_logprobs == "probe":
        return (MODE_FIRST_TOKEN, MODE_STRUCTURED)
    return (MODE_FIRST_TOKEN,)


def expected_modes_of(role: RoleSettings, backend: BackendSettings) -> tuple[str, ...]:
    """`expected_answer_modes` for a configured role and its backend (the adapter's static logprobs support is read here)."""
    return expected_answer_modes(role.mode, get_adapter(backend.provider).supports_logprobs, backend.logprobs)
