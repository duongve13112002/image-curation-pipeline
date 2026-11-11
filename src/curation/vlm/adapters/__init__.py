"""Provider adapters: build the request body of one provider from a role and read its answer."""

from __future__ import annotations

from ..errors import VlmConfigError
from .anthropic import AnthropicAdapter
from .base import Adapter
from .gemini import GeminiAdapter
from .openai_compatible import OpenAICompatibleAdapter


def get_adapter(provider: str) -> Adapter:
    if provider == "openai_compatible":
        return OpenAICompatibleAdapter()
    if provider == "anthropic":
        return AnthropicAdapter()
    if provider == "gemini":
        return GeminiAdapter()
    raise VlmConfigError(f"provider {provider!r} has no adapter")
