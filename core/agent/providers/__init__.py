# -*- coding: utf-8 -*-
"""LLM providers of the agent: one adapter per wire format, chosen by :func:`create_provider`."""
from __future__ import annotations

from .anthropic_messages import AnthropicProvider
from .base import Provider, ProviderConfig
from .ollama_chat import OllamaChatProvider
from .openai_chat import OpenAIChatProvider
from .filtermate_cloud import FilterMateCloudProvider
from ..cloud_session import DEFAULT_URL as CLOUD_URL
from .. import served

KIND_ANTHROPIC = "anthropic"
KIND_OPENAI_COMPATIBLE = "openai_compatible"
KIND_OLLAMA = "ollama"
KIND_FILTERMATE_CLOUD = "filtermate_cloud"

# Where each known service lives. The model is always the user's choice.
PRESETS = {
    "filtermate_cloud": (KIND_FILTERMATE_CLOUD, CLOUD_URL),
    "anthropic": (KIND_ANTHROPIC, "https://api.anthropic.com"),
    "mistral": (KIND_OPENAI_COMPATIBLE, "https://api.mistral.ai/v1"),
    "openai": (KIND_OPENAI_COMPATIBLE, "https://api.openai.com/v1"),
    # Ollama's own API: its OpenAI-compatible one cannot ask for more than 4096 tokens of context (ollama_chat.py).
    "ollama": (KIND_OLLAMA, "http://localhost:11434"),
}


def create_provider(config: ProviderConfig) -> Provider:
    """The adapter for ``config.kind``.

    Raises:
        ValueError: Unknown kind, no model, or a base URL that is refused.
    """
    if not config.model:
        raise ValueError("no model chosen")
    if served.STUBBED and config.kind != KIND_FILTERMATE_CLOUD:
        # The published plugin holds references, not the texts of the agent (core/agent/served.py): only the service
        # that holds them can answer.
        raise ValueError("This version of FilterMate works with a FilterMate Cloud account.")
    if config.kind == KIND_ANTHROPIC:
        return AnthropicProvider(config)
    if config.kind == KIND_OPENAI_COMPATIBLE:
        return OpenAIChatProvider(config)
    if config.kind == KIND_OLLAMA:
        return OllamaChatProvider(config)
    if config.kind == KIND_FILTERMATE_CLOUD:
        return FilterMateCloudProvider(config)
    raise ValueError(f"unknown provider kind {config.kind!r}")
