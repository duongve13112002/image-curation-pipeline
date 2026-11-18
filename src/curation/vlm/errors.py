"""Named errors of the S7 VLM client. A message never holds a key, a header or a request body."""

from __future__ import annotations


class VlmError(Exception):
    """Base of every error the client raises on purpose."""


class VlmConfigError(VlmError, ValueError):
    """A profile value the client cannot use; the message starts with the dotted key."""


class CredentialError(VlmError):
    """The key file of a provider is missing, unreadable, outside `.secrets/`, empty or malformed.

    The message names the profile path of the file, never its content."""


class BudgetError(VlmError):
    """Base of the call-budget errors: no request was sent."""


class BudgetNotSet(BudgetError):
    """`vlm.budget_calls.<backend>` holds a sentinel (`ask_user`, `fit_from_pilot`): every request is refused."""


class BudgetExhausted(BudgetError):
    """The hard call limit of a backend is spent (all runs together); the request was not sent."""


class LedgerError(VlmError):
    """The shared call ledger cannot be read or written, so no request may be sent."""


class ImageError(VlmError):
    """The image cannot be prepared (undecodable, unsupported format or size)."""


class RequestTooLarge(VlmError):
    """The prepared images of one request sum to more bytes than `vlm.backends.<name>.max_request_image_bytes`; the
    request was neither counted nor sent (T-CTXGEN)."""


class ImageTransportUnsupported(VlmError):
    """The role asks for an image transport the provider or the request cannot honour (for example `file_url`)."""


class CapabilityMismatch(VlmError):
    """A response contradicts the capability the run decided on (logprobs expected and absent): the mode is never
    switched silently, because two modes must not mix in one calibration."""


class ProviderError(VlmError):
    """Base of the errors that come from the provider's answer or from the connection."""


class ProviderRejected(ProviderError):
    """A non-transient 4xx answer (or a 3xx): the request is never retried and never repaired by guessing."""

    def __init__(self, message: str, *, status: int, detail: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        # the provider's own error text, already scrubbed of the key and cut (`redact_cut`): what a stored row may
        # keep as the reason of a final rejection. Never a header, never a request body.
        self.detail = detail


class ProviderUnavailable(ProviderError):
    """Retries of a transient failure are spent (rate limit, overload, 5xx, timeout, connection)."""

    def __init__(self, message: str, *, status: int | None, attempts: int) -> None:
        super().__init__(message)
        self.status = status
        self.attempts = attempts


class QuotaExhausted(ProviderUnavailable):
    """The last answer was a rate-limit (429) after the retries: the remaining work goes to review, not to reject."""


class MalformedResponse(ProviderError):
    """A 2xx answer whose body is not the documented shape; counted, never retried."""


class UnexpectedFailure(VlmError):
    """An exception type nobody planned for ended one request (a bug in a parser or in the client, or a body of a
    shape no test covered). It is that request's outcome only: the other requests of the run are unaffected, and
    the message holds the exception type and a scrubbed, cut piece of its text, never a key."""


class TransportError(VlmError):
    """A connection-level failure (timeout, refused, reset, TLS); `kind` names it, the text is scrubbed."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(f"{kind}: {message}")
        self.kind = kind
