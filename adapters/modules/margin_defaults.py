# -*- coding: utf-8 -*-
"""The buttons of the margin the user showed or hid for every panel that reads a kind of layer
(``core/modules/margin_tools.py``), kept in the settings of QGIS: they follow the user from one project to another."""
from __future__ import annotations

import json
import logging
from typing import Dict, Mapping

from ...core.modules import margin_tools

logger = logging.getLogger("FilterMate.Modules")

KEY = "filter_mate/panels/margin/{kind}"


def _settings():
    from qgis.core import QgsSettings
    return QgsSettings()


def read_all() -> Dict[str, Dict[str, bool]]:
    """The choice of each kind; an unreadable one is none."""
    found: Dict[str, Dict[str, bool]] = {}
    try:
        settings = _settings()
        for kind in margin_tools.KINDS:
            raw = settings.value(KEY.format(kind=kind), "", type=str) or ""
            try:
                choice = margin_tools.clean(json.loads(raw)) if raw else {}
            except ValueError:
                choice = {}
            if choice:
                found[kind] = choice
    except (ImportError, RuntimeError, TypeError):
        logger.debug("The buttons of the margins were not read", exc_info=True)
    return found


def write(kind: str, choice: Mapping[str, bool]) -> None:
    if kind not in margin_tools.KINDS:
        raise ValueError(f"no kind of layer {kind!r}")
    cleaned = margin_tools.clean(choice, strict=True)
    settings = _settings()
    if cleaned:
        settings.setValue(KEY.format(kind=kind), json.dumps(cleaned, sort_keys=True))
    else:
        settings.remove(KEY.format(kind=kind))
