# -*- coding: utf-8 -*-
"""LLM providers of the agent: one adapter per wire format, chosen by :func:`create_provider`.

The plugin of FilterMate Cloud (``served.CLOUD_ONLY``) offers its service alone: the adapters of the other providers
(openai_chat.py, ollama_chat.py, model_list.py) stay in the repository, out of its zip (scripts/served_stubs.py), so
each is read only when a provider of its kind is made. anthropic_messages.py stays in both: FilterMate Cloud speaks
its format.
"""
from __future__ import annotations

from .base import Provider, ProviderConfig
from .filtermate_cloud import FilterMateCloudProvider
from ..cloud_session import DEFAULT_URL as CLOUD_URL
from .. import served

KIND_ANTHROPIC = "anthropic"
KIND_OPENAI_COMPATIBLE = "openai_compatible"
KIND_OLLAMA = "ollama"
KIND_FILTERMATE_CLOUD = "filtermate_cloud"

# Where each known service lives. The model is always the user's choice.
ALL_PRESETS = {
    "filtermate_cloud": (KIND_FILTERMATE_CLOUD, CLOUD_URL),
    "anthropic": (KIND_ANTHROPIC, "https://api.anthropic.com"),
    "mistral": (KIND_OPENAI_COMPATIBLE, "https://api.mistral.ai/v1"),
    "openai": (KIND_OPENAI_COMPATIBLE, "https://api.openai.com/v1"),
    # Ollama's own API: its OpenAI-compatible one cannot ask for more than 4096 tokens of context (ollama_chat.py).
    "ollama": (KIND_OLLAMA, "http://localhost:11434"),
}


def offered(cloud_only: bool) -> dict:
    """The presets a copy offers: FilterMate Cloud alone in the plugin of FilterMate Cloud."""
    return {name: place for name, place in ALL_PRESETS.items() if not cloud_only or place[0] == KIND_FILTERMATE_CLOUD}


# What this copy offers: the settings, the menu of the providers and the agent list these and no other.
PRESETS = offered(served.CLOUD_ONLY)
CLOUD_ONLY_REFUSAL = "This version of FilterMate works with a FilterMate Cloud account."


def create_provider(config: ProviderConfig) -> Provider:
    """The adapter for ``config.kind``.

    Raises:
        ValueError: Unknown kind, no model, or a base URL that is refused.
    """
    if not config.model:
        raise ValueError("no model chosen")
    if (served.STUBBED or served.CLOUD_ONLY) and config.kind != KIND_FILTERMATE_CLOUD:
        # The published plugin holds references, not the texts of the agent (core/agent/served.py): only the service
        # that holds them can answer.
        raise ValueError(CLOUD_ONLY_REFUSAL)
    if config.kind == KIND_ANTHROPIC:
        from .anthropic_messages import AnthropicProvider
        return AnthropicProvider(config)
    if config.kind == KIND_OPENAI_COMPATIBLE:
        from .openai_chat import OpenAIChatProvider
        return OpenAIChatProvider(config)
    if config.kind == KIND_OLLAMA:
        from .ollama_chat import OllamaChatProvider
        return OllamaChatProvider(config)
    if config.kind == KIND_FILTERMATE_CLOUD:
        return FilterMateCloudProvider(config)
    raise ValueError(f"unknown provider kind {config.kind!r}")
