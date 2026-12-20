# -*- coding: utf-8 -*-
"""The buttons of the margin the user showed or hid for every panel that reads a kind of layer
(``core/modules/margin_tools.py``), kept in the configuration of FilterMate (config.json, 18/12/2026): they follow the
user from one project to another, and the Configuration tab shows them.

One setting per kind, ``APP.DOCKWIDGET.MARGIN_TOOLS.<kind>_margin_hidden``: the names of the buttons to hide as text, as
``APP.DOCKWIDGET.EXPLORING_TOOLS.<kind>_hidden`` does for the EXPLORING rail. With the dock open the setting is
changed as an edit of the Configuration tree is (``ConfigModelManager.apply_settings``: the tree, the file and the
handlers of a change follow, so the margins say it at once); without a dock it is written in config.json, atomically.

They were kept in the settings of QGIS (``filter_mate/panels/margin/<kind>``) by the version before. This module does
not read those: ``config/config.py`` moves them, once, when it loads the configuration (``_migrate_config``, marker
``APP.DOCKWIDGET.MARGIN_TOOLS_MOVED``), and removes them once config.json is written.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Mapping, Optional

from ...core.modules import margin_tools

logger = logging.getLogger("FilterMate.Modules")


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
    cannot be read or written: it is not replaced by one that holds this alone)."""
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
    try:
        if os.path.exists(target):
            data = _config_file()
            if data is None:
                raise RuntimeError(f"{target} cannot be read: not changed")
        set_leaf(data, path, text, load_default())
        _write_config_json(target, data)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"{target} not written ({exc})") from exc


def read_all(dock: Any = None) -> Dict[str, Dict[str, bool]]:
    """The choice of each kind (``{name of a button: False}``); a kind with none hides nothing.

    Args:
        dock: The dock whose configuration is in use; none: config.json as it is on disk.
    """
    found: Dict[str, Dict[str, bool]] = {}
    try:
        config = _config(dock)
        for kind in margin_tools.KINDS:
            choice = margin_tools.choice_of_text(kind, _leaf(config, kind))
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
