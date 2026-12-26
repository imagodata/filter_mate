# -*- coding: utf-8 -*-
"""The personal keys (Anthropic, Mistral, OpenAI) an earlier version left in the authentication database of QGIS.

The agent works with a FilterMate Cloud account alone since 2026-12-26 and reads none of them. They are the user's: they
are only deleted once the user said yes (``ui/controllers/agent_former_keys.py``), who is asked once.
"""
import json
from typing import Dict, Iterable

from qgis.core import QgsApplication, QgsSettings

from .settings import CLOUD_PRESET, delete_own_key, own_key_listed

_PREFIX = "filter_mate/agent/"
_ASKED = _PREFIX + "former_keys_asked"
_NAMES = {"anthropic": "Anthropic", "mistral": "Mistral", "openai": "OpenAI", "ollama": "Ollama"}


def _rows(settings, name: str) -> list:
    try:
        rows = json.loads(str(settings.value(_PREFIX + name, "[]") or "[]"))
    except (ValueError, RecursionError):
        return []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def former_keys() -> Dict[str, str]:
    """The service of each key an earlier version saved and QGIS still holds, by reference: its name, or the address the
    user had typed. Reads no key, so asks for no master password. Empty once the question was asked."""
    settings = QgsSettings()
    if settings.value(_ASKED, False, type=bool):
        return {}
    in_use = {name: str(settings.value(_PREFIX + name, "") or "") for name in ("preset", "base_url", "authcfg")}
    # The three places of a reference: the provider in use, those set up beside it, and the one replaced by the Cloud
    saved = [in_use] + _rows(settings, "providers") + _rows(settings, "former_provider")
    sessions = {str(settings.value(name, "") or "") for name in settings.allKeys()
                if name.startswith(_PREFIX + "cloud_auth/")}
    found = {}
    for row in saved:
        preset, reference = str(row.get("preset") or "anthropic"), str(row.get("authcfg") or "")
        if preset == CLOUD_PRESET:
            sessions.add(reference)
        elif reference:
            found[reference] = str(row.get("base_url") or "") or _NAMES.get(preset, preset)
    manager = QgsApplication.authManager() if set(found) - sessions else None
    if manager is None or manager.isDisabled():
        return {}
    return {reference: name for reference, name in found.items()
            if reference not in sessions and own_key_listed(manager, reference)}


def set_asked(asked: bool) -> None:
    QgsSettings().setValue(_ASKED, asked)


def delete_former_keys(references: Iterable[str]) -> bool:
    """Delete the keys the user agreed to delete; True when each one went.

    Raises:
        KeyStoreError: The database is locked or unavailable.
    """
    return all([delete_own_key(reference) for reference in references])  # a list: each one is tried
