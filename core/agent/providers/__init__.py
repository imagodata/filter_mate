# -*- coding: utf-8 -*-
"""What answers the agent: FilterMate Cloud, made by :func:`create_provider`.

The service speaks the Messages format of Anthropic (anthropic_messages.py); filtermate_cloud.py adds to it the session of
the account, the identifiers of the requests and the references to the texts the service holds.
"""
from __future__ import annotations

from .base import Provider, ProviderConfig
from .filtermate_cloud import CLOUD_URL, FilterMateCloudProvider  # noqa: F401 - CLOUD_URL: for the settings and the panel


def create_provider(config: ProviderConfig) -> Provider:
    """FilterMate Cloud for ``config``; an empty address is the usual one of the service.

    Raises:
        ValueError: No model, or a base URL that is refused.
    """
    if not config.model:
        raise ValueError("no model chosen")
    return FilterMateCloudProvider(config)
