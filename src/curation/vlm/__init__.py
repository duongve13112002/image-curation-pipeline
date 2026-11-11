"""S7 VLM client (T-012a): concurrent verifier requests over HTTP to the configured provider, with a capability
probe, the structured-answer fallback, warn-and-continue for unsupported fields, image preparation and a hard,
shared call budget. Stage design: docs/stages/S7-vlm.md; wire shapes: contracts/vlm-request.md."""

from .client import VlmClient
from .errors import (
    BudgetError,
    BudgetExhausted,
    BudgetNotSet,
    CapabilityMismatch,
    CredentialError,
    ImageError,
    ImageTransportUnsupported,
    LedgerError,
    MalformedResponse,
    ProviderError,
    ProviderRejected,
    ProviderUnavailable,
    QuotaExhausted,
    TransportError,
    UnexpectedFailure,
    VlmConfigError,
    VlmError,
)
from .settings import VlmSettings
from .types import ClientWarning, FirstTokenScore, Outcome, StructuredAnswer, VlmRequest, VlmResult

__all__ = [
    "BudgetError",
    "BudgetExhausted",
    "BudgetNotSet",
    "CapabilityMismatch",
    "ClientWarning",
    "CredentialError",
    "FirstTokenScore",
    "ImageError",
    "ImageTransportUnsupported",
    "LedgerError",
    "MalformedResponse",
    "Outcome",
    "ProviderError",
    "ProviderRejected",
    "ProviderUnavailable",
    "QuotaExhausted",
    "StructuredAnswer",
    "TransportError",
    "UnexpectedFailure",
    "VlmClient",
    "VlmConfigError",
    "VlmError",
    "VlmRequest",
    "VlmResult",
    "VlmSettings",
]
