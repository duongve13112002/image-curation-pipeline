"""Data shapes the client takes and returns. A first-token score and a structured answer are different types on
purpose: a verbal confidence is not a probability and has no accessor that pretends to be one (decision 53)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Warning codes of vlm_calls.warnings (contracts/README.md, Warnings)
PARAM_UNSUPPORTED = "PARAM_UNSUPPORTED"
SCORING_FALLBACK = "SCORING_FALLBACK"
PROVIDER_REFUSED = "PROVIDER_REFUSED"
QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
IMAGE_FORMAT_CHANGED = "IMAGE_FORMAT_CHANGED"
# T-AF-27: the EXIF orientation could not be applied; the decodable pixels are sent as stored (R-001)
IMAGE_ORIENTATION_IGNORED = "IMAGE_ORIENTATION_IGNORED"
PARAM_OVERRIDDEN = (
    "PARAM_OVERRIDDEN"  # a profile value (extra_body, extra_headers) replaced what the client built
)

# Result statuses
OK = "ok"
REFUSED = "refused"
SCHEMA_INVALID = "schema_invalid"
NON_LETTER_FIRST_TOKEN = "non_letter_first_token"

# Scoring modes of a result
MODE_FIRST_TOKEN = "score_first_token"
MODE_STRUCTURED = "structured_answer"
MODE_GENERATE = "generate"


@dataclass(frozen=True, slots=True)
class ClientWarning:
    code: str
    field: str | None
    message: str


@dataclass(frozen=True, slots=True)
class VlmRequest:
    """One verifier request. The prompt text is built by the stage (prompts/README.md); the client only sends it.

    `image` holds the bytes of the image file (a thumbnail from a shard or the original); `image_path` is needed
    only for the `file_url` transport, a path on the server's own disk. `answer_letters` are the options of the
    prompt, in the caller's hands (the prompt contract fixes them, not the client).

    `images` (T-CTXGEN) is the ordered form of a `generate` request on several images: each entry is sent as the text
    part `image_labels[i]` (the prompt contract's label, for example `Image 1:`) followed by the image, all before the
    prompt text; `image_paths[i]` is its server path for `file_url` (empty: none). A request uses `image` or `images`,
    never both; a scoring request (first-token or structured) keeps the one-image form its calibration is bound to."""

    request_id: str
    role: str
    prompt_text: str
    image: bytes | None = None
    image_path: str | None = None
    answer_letters: tuple[str, ...] = ()
    fallback_prompt_text: str | None = None
    images: tuple[bytes, ...] = ()
    image_paths: tuple[str | None, ...] = ()
    image_labels: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FirstTokenScore:
    """Letter probabilities from the logprobs of the first generated token.

    `mass` holds the raw probability of every letter that was returned; `p` normalises over the letters present
    when none is missing, else it is None (a missing letter makes the normaliser unknown, never guess it);
    `missing_upper_bound` is the probability bound of every missing letter (the smallest returned logprob);
    `outside_mass` is the returned probability mass of tokens that are not an answer letter."""

    first_token: str
    mass: dict[str, float]
    p: dict[str, float] | None
    incomplete_letters: tuple[str, ...]
    missing_upper_bound: float | None
    outside_mass: float
    top_logprobs: tuple[tuple[str, float], ...]


@dataclass(frozen=True, slots=True)
class StructuredAnswer:
    """The fallback answer: a chosen option and a VERBAL confidence per option. Not a probability; it needs its own
    calibration per backend and model (VLM_VERIFIER_RULES rule 3)."""

    choice: str
    verbal_confidence: dict[str, float]


@dataclass(frozen=True, slots=True)
class SentImage:
    """What the client actually put on the wire for the request's image (decision 89, `accepted_image_formats`): the
    media type, the pixel size, the byte count and whether it is a re-encoded copy (False: the original bytes)."""

    mime: str
    width: int
    height: int
    size_bytes: int
    resized: bool


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """The token counts a provider reported for one answer, each read from that provider's documented field (N127,
    N128, N185); None when the provider sent none. The counts are verbatim, never derived: whether `output` already
    holds the `thinking` tokens depends on the provider (Anthropic and OpenAI-style: included; Gemini: counted
    separately), so a cost figure is made from the provider's own rule, not by adding two columns blindly."""

    input: int | None = None
    output: int | None = None
    thinking: int | None = None


@dataclass(frozen=True, slots=True)
class VlmResult:
    request_id: str
    role: str
    backend: str
    provider: str
    model_id: str
    scoring_mode: str
    status: str
    first_token: FirstTokenScore | None
    structured: StructuredAnswer | None
    text: str | None
    parsed: Any
    warnings: tuple[ClientWarning, ...]
    request_hash: str
    latency_ms: float
    attempts: int
    endpoint_index: int
    usage: dict[str, Any] | None
    budget_used: int
    probe: bool
    raw: dict[str, Any] = field(default_factory=dict)  # the scrubbed response body, for audit and replay
    image_sent: SentImage | None = None  # None: the request carried no image (or used the `images` form)
    images_sent: tuple[SentImage, ...] = ()  # the `images` form: what was sent for each image, in order
    tokens: TokenUsage = field(default_factory=TokenUsage)  # the provider's documented usage counts


@dataclass(frozen=True, slots=True)
class Outcome:
    """One entry of `VlmClient.run`: a result, or the named error that stopped that request.

    `attempts_sent` is the number of attempts of this request that reached the transport (each was counted by the
    ledger first); `sent` is derived from it, so a request that was refused after an earlier attempt already left
    the client is `sent` and one that failed before any attempt is not."""

    request_id: str
    result: VlmResult | None
    error: Exception | None
    attempts_sent: int

    @property
    def sent(self) -> bool:
        return self.attempts_sent > 0
