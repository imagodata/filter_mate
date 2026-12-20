# -*- coding: utf-8 -*-
"""The buttons of the margin the user showed or hid for every panel that reads a kind of layer
(``core/modules/margin_tools.py``), kept in the configuration of FilterMate (config.json, 18/12/2026): they follow the
user from one project to another, and the Configuration tab shows them.

One setting per kind, ``APP.DOCKWIDGET.MARGIN_TOOLS.<kind>_margin_hidden``: the names of the buttons to hide as text, as
``APP.DOCKWIDGET.EXPLORING_TOOLS.<kind>_hidden`` does for the EXPLORING rail. With the dock open the setting is
changed as an edit of the Configuration tree is (``ConfigModelManager.apply_settings``: the tree, the file and the
handlers of a change follow, so the margins say it at once); without a dock it is written in config.json, atomically.

They were kept in the settings of QGIS (``filter_mate/panels/margin/<kind>``) until the version that made this module
read config.json. ``migrate`` moves what it finds there, once.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Mapping, Optional

from ...core.modules import margin_tools

logger = logging.getLogger("FilterMate.Modules")

KEY = "filter_mate/panels/margin/{kind}"  # the settings of QGIS of before: read to be moved, then removed

_migrating = False


def _settings():
    from qgis.core import QgsSettings
    return QgsSettings()


def _leaf(config: Any, kind: str) -> Any:
    """The value of the setting of ``kind`` in ``config`` (wrapped ``{"value": ...}`` or raw); None when absent."""
    node = config
    for key in margin_tools.SETTING_PATHS[kind].split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node.get("value") if isinstance(node, dict) else node


def _config_file() -> Optional[dict]:
    """config.json as it is on disk (the path in use); None when it cannot be read."""
    from ...config.config import get_config_json_path
    try:
        with open(get_config_json_path(), "r", encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _config(dock: Any = None) -> Optional[dict]:
    """The configuration in use: the one of the open dock, else config.json."""
    live = getattr(dock, "CONFIG_DATA", None)
    return live if isinstance(live, dict) else _config_file()


def _store(kind: str, text: str, dock: Any = None) -> None:
    """The setting of ``kind`` set to ``text``, kept. RuntimeError when it cannot be now (the dock is not ready, the file
    cannot be read: it is not replaced by one that holds this alone)."""
    path = margin_tools.SETTING_PATHS[kind]
    manager = getattr(dock, "_config_model_manager", None)
    apply_settings = getattr(manager, "apply_settings", None)
    if callable(apply_settings):  # the tree is where the dock saves from: a write beside it would be lost
        apply_settings({path: text})
        return
    from ...config.config import _write_config_json, get_config_json_path
    from ...core.agent.settings_reference import load_default, set_leaf
    target = get_config_json_path()
    data: Any = {}
    if os.path.exists(target):
        data = _config_file()
        if data is None:
            raise RuntimeError(f"{target} cannot be read: not changed")
    set_leaf(data, path, text, load_default())
    try:
        _write_config_json(target, data)
    except OSError as exc:
        raise RuntimeError(f"{target} not written ({exc})") from exc


def _legacy(kind: str, settings: Any) -> Dict[str, bool]:
    """What the settings of QGIS hold for ``kind``; an unreadable value is none."""
    raw = settings.value(KEY.format(kind=kind), "", type=str) or ""
    try:
        return margin_tools.clean(json.loads(raw)) if raw else {}
    except ValueError:
        logger.debug("The buttons of the margins of %s kept in the settings of QGIS were dropped", kind, exc_info=True)
        return {}


def migrate(dock: Any = None) -> Dict[str, Dict[str, bool]]:
    """Move the choices kept in the settings of QGIS to the configuration, once.

    A kind with a value in the settings of QGIS and none in the configuration gets it there, then the settings of QGIS
    forget it. A value the configuration already holds is never replaced (the settings of QGIS then forget theirs: the
    configuration is what counts since this version). Nothing is forgotten before it is kept: when the configuration
    cannot be written now, the settings of QGIS keep theirs and it is tried again at the next read.

    Returns:
        What could not be moved yet, as the choice of each kind: ``read_all`` shows it meanwhile.
    """
    global _migrating
    pending: Dict[str, Dict[str, bool]] = {}
    if _migrating:
        return pending
    try:
        settings = _settings()
        found = [(kind, settings.value(KEY.format(kind=kind), "", type=str) or "") for kind in margin_tools.KINDS]
    except (ImportError, RuntimeError, TypeError):
        logger.debug("The buttons of the margins were not read from the settings of QGIS", exc_info=True)
        return pending
    _migrating = True
    try:
        for kind, raw in found:
            if not raw:
                continue
            moved = _legacy(kind, settings)
            config_now = _config(dock)
            text = "" if margin_tools.hidden_names(kind, _leaf(config_now, kind)) else \
                margin_tools.text_of_choice(kind, moved)
            if text:
                try:
                    _store(kind, text, dock)
                except (RuntimeError, OSError, ValueError):
                    logger.debug("The buttons of the margins of %s were not moved to the configuration", kind,
                                 exc_info=True)
                    pending[kind] = margin_tools.choice_of_text(kind, text)
                    continue
            settings.remove(KEY.format(kind=kind))
    except (RuntimeError, TypeError):
        logger.debug("The buttons of the margins were not moved to the configuration", exc_info=True)
    finally:
        _migrating = False
    return pending


def read_all(dock: Any = None) -> Dict[str, Dict[str, bool]]:
    """The choice of each kind (``{name of a button: False}``); a kind with none hides nothing.

    Args:
        dock: The dock whose configuration is in use; none: config.json as it is on disk.
    """
    found: Dict[str, Dict[str, bool]] = {}
    try:
        pending = migrate(dock)
        config = _config(dock)
        for kind in margin_tools.KINDS:
            choice = margin_tools.choice_of_text(kind, _leaf(config, kind)) or pending.get(kind, {})
            if choice:
                found[kind] = choice
    except (ImportError, RuntimeError, TypeError):
        logger.debug("The buttons of the margins were not read", exc_info=True)
    return found


def write(kind: str, choice: Mapping[str, bool], dock: Any = None) -> None:
    """Keep the choice of ``kind``: what it hides, as the setting says it."""
    if kind not in margin_tools.KINDS:
        raise ValueError(f"no kind of layer {kind!r}")
    _store(kind, margin_tools.text_of_choice(kind, margin_tools.clean(choice, strict=True)), dock)
