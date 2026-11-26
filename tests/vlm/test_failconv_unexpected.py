"""T-FAILCONV part 2 (decision 523, S31): a request's unexpected failure is rendered through the one total conversion,
so a `str` subclass returned by `__str__` (which overrides `__contains__` and `replace`) cannot carry the key past
the redaction. The exception, the `str` subclass and the key are labelled test doubles."""

from __future__ import annotations

from types import SimpleNamespace

from curation.vlm.client import VlmClient
from curation.vlm.errors import UnexpectedFailure
from curation.vlm.secret import Secret

KEY = "dummy-key-7781"  # test-only; never a real credential


class _Sneaky(str):
    """Test double: a `str` subclass that hides the key from the scrub and renders as itself."""

    def __contains__(self, item: object) -> bool:
        return False

    def replace(self, *args: object, **kwargs: object) -> str:  # type: ignore[override]
        return self

    def __str__(self) -> str:
        return self


def test_unexpected_failure_text_never_carries_the_key() -> None:
    owner = SimpleNamespace(_secrets={"b": Secret(KEY)})
    failure = VlmClient._unexpected(owner, ValueError(_Sneaky(f"echo {KEY}")), "b")  # type: ignore[arg-type]
    assert type(failure) is UnexpectedFailure
    assert KEY not in str(failure)
