# -*- coding: utf-8 -*-
"""Which tool buttons the EXPLORING rail shows for each kind of layer: the names, and how a setting reads.

Plain Python, no Qt. The rail of EXPLORING changes with the kind of the current layer (vector, raster, point cloud),
and the user may hide some of its buttons for each kind: ``APP.DOCKWIDGET.EXPLORING_TOOLS.<kind>_hidden`` holds the
short names of the buttons hidden, as text (``"zoom, identify"``). The list of the hidden ones, not of the shown
ones, so that an explicit empty setting shows every button. Fresh configurations use DEFAULT_HIDDEN to keep
five tools and the More menu visible. Existing choices and configurations without these settings need no migration.

What each name stands for on screen (the Qt button) is in ``ui/controllers/exploring_tool_choice.py``.

Reading a setting never fails: nothing, a number, a name no button has, a name twice, a list instead of text all give
the buttons that can be read, and a name that is wrong hides nothing. The ``more`` button is never hidden, whatever the
setting holds (``LOCKED``). What the agent and the setup may write (the names among those of the setting, ``names`` in
config.default.json) is checked by ``core/agent/settings_reference.py``.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, FrozenSet, Iterable, List, Tuple

logger = logging.getLogger(__name__)

VECTOR, RASTER, POINT_CLOUD = "vector", "raster", "point_cloud"
KINDS = (VECTOR, RASTER, POINT_CLOUD)

SECTION = "APP.DOCKWIDGET.EXPLORING_TOOLS"
SETTING_PATHS: Dict[str, str] = {kind: f"{SECTION}.{kind}_hidden" for kind in KINDS}

# The buttons of the rail of each kind, top to bottom. The same name can stand for two buttons of two kinds
# (``link``: the link of the single and multiple selections of a vector layer, the link of the range to the style
# of a raster; ``zoom``, ``preview``, ``reset``: the shared buttons of the dock).
TOOLS: Dict[str, Tuple[str, ...]] = {
    VECTOR: ("zoom", "sync", "identify", "follow", "link", "more", "reset"),
    RASTER: ("zoom", "preview", "pipette", "detector", "similar", "link", "more", "reset"),
    POINT_CLOUD: ("zoom", "preview", "identify", "object", "value_pipette", "zone", "more", "reset"),
}

# A fresh setup keeps five tools plus More; an explicit empty setting still shows all of them.
DEFAULT_HIDDEN: Dict[str, Tuple[str, ...]] = {
    VECTOR: ("reset",),
    RASTER: ("similar", "reset"),
    POINT_CLOUD: ("zone", "reset"),
}

# Reset lives in the More tools menu of every kind of layer: the rail shows its button only when the layout of
# a project pins it there. The setting of the workstation still reads the name (older settings hold it) and no
# longer acts on it, and the setup does not ask about it.
IN_MORE: FrozenSet[str] = frozenset({"reset"})

# Modes of a vector layer that EXPLORING keeps in its More tools menu with the row of tabs (``SECTION_HEADERS`` =
# ``rail``): its margin holds what acts on the map. Agents and layouts still drive their buttons.
MODES_IN_MORE: FrozenSet[str] = frozenset({"link"})

# What the workstation setting never hides: the "more" button is the way to the functions that live only in its menu
# (zone selection, the target of the object detector, the shape of the zone, the QGIS tools, reset), and
# the one button that always stays on the rail: the rail is never empty, and a right-click on it brings the others
# back. A project's shared layout editor can also recover buttons from the dock title, so its independent
# project choices may hide this button too. The other buttons only start a tool or turn a mode on, and the group each belongs to (the pipette, the
# classes, the ranges, the single / multiple selections...) stays usable from its own widgets.
LOCKED: FrozenSet[str] = frozenset({"more"})


def selects_by_default(config_data: Any) -> bool:
    """Whether a layer FilterMate meets for the first time has its choices selected on the map: with the row of tabs
    (``SECTION_HEADERS`` = ``rail``, the default), a choice selects and Filter filters (asked on 16/12/2026). With the
    rails or the headers stacked, « Select » is off until it is clicked, as in 5.1.1."""
    try:
        node = config_data["APP"]["DOCKWIDGET"]["SECTION_HEADERS"]
    except (KeyError, TypeError):
        return True
    value = node.get("value") if isinstance(node, dict) else node
    return not (isinstance(value, str) and value.strip().lower() in ("rails", "stacked"))


_SEPARATORS = ",;|\n\r\t"
_QUOTES = "\"'[](){}`"
_reported = set()


def _name(text: str) -> str:
    """One name as the rail writes it: lower case, ``Value-Pipette`` and ``value pipette`` are ``value_pipette``."""
    return "_".join(text.strip(_QUOTES + " ").lower().replace("-", " ").split())


def _words(raw: Any, known: Iterable[str] = ()) -> List[str]:
    """The names a setting holds, in the order written: ``"Zoom; identify"``, ``"zoom identify"``, ``["zoom"]``,
    ``'["zoom", "identify"]'``, ``"zoom|identify"``.

    Names are separated by a comma, a semicolon, a bar or a line break; a part that is not a name of ``known`` is read
    again as names separated by blanks (a name written with a blank, ``value pipette``, is one name)."""
    if isinstance(raw, str):
        text = raw
        for separator in _SEPARATORS[1:]:
            text = text.replace(separator, _SEPARATORS[0])
        parts: Iterable[Any] = text.split(_SEPARATORS[0])
    elif isinstance(raw, (list, tuple, set, frozenset)):
        parts = raw
    else:
        return []
    names = set(known)
    words: List[str] = []
    for part in parts:
        if not isinstance(part, str):
            continue
        word = _name(part)
        if not word:
            continue
        if word in names or not names:
            words.append(word)
            continue
        words.extend(_blank_names(part, names))
    return words


def _blank_names(part: str, names: set) -> List[str]:
    """``"value pipette zoom"``: the longest run of blank-separated words that is a name, then the next one."""
    tokens = [token for token in (_name(piece) for piece in part.replace("-", " ").split()) if token]
    found, at = [], 0
    while at < len(tokens):
        for end in range(len(tokens), at, -1):
            joined = "_".join(tokens[at:end])
            if joined in names or end == at + 1:
                found.append(joined)
                at = end
                break
    return found


def _report(kind: str, words: Iterable[str], own: Iterable[str]) -> None:
    """One line in the log, once per name, for a name of a setting that no button of the rail has."""
    for word in words:
        if (kind, word) not in _reported and word not in own:
            _reported.add((kind, word))
            logger.warning(f"EXPLORING tools: '{word}' is not a button of the {kind} rail (it has "
                           f"{', '.join(name for name in own if name not in LOCKED)}): ignored")


def tools_of(kind: str) -> Tuple[str, ...]:
    """The names of the buttons of the rail of ``kind``; none for a kind that is not one of the three."""
    return TOOLS.get(kind, ())


def hidden_for(kind: str, raw: Any) -> FrozenSet[str]:
    """The names hidden on the rail of ``kind`` by the setting ``raw``: those of its buttons, none of the locked.
    A name no button has is left out, and said once in the log."""
    own = tuple(tools_of(kind))
    words = _words(raw, own)
    if kind == VECTOR:
        words = [word for word in words if word != "zone"]  # old profiles could hide the separate vector Zone
    if own:
        _report(kind, words, own)
    return frozenset(word for word in words if word in set(own) - LOCKED)


def shown_for(kind: str, raw: Any) -> Tuple[str, ...]:
    """The names shown on the rail of ``kind`` by the setting ``raw``, in the order of the rail."""
    hidden = hidden_for(kind, raw)
    return tuple(name for name in tools_of(kind) if name not in hidden)


def format_hidden(kind: str, hidden: Iterable[str]) -> str:
    """The text of the setting for the names ``hidden``: those of the rail of ``kind`` in its order, none locked."""
    wanted = set(hidden)
    return ", ".join(name for name in tools_of(kind) if name in wanted and name not in LOCKED)


def setting_from_shown(kind: str, shown: Iterable[str]) -> str:
    """The text of the setting when ``shown`` are the names kept on the rail of ``kind``: the others are hidden."""
    kept = set(shown)
    return format_hidden(kind, (name for name in tools_of(kind) if name not in kept))


def hidden_in_config(config_data: Any, kind: str) -> FrozenSet[str]:
    """The names hidden for ``kind`` in the configuration in use (wrapped ``{"value": ...}`` or raw leaf); nothing
    for a configuration that has no such setting, or that is not a configuration."""
    node: Any = config_data
    for key in SETTING_PATHS.get(kind, "").split("."):
        if not isinstance(node, dict) or key not in node:
            return frozenset()
        node = node[key]
    if isinstance(node, dict):
        node = node.get("value")
    return hidden_for(kind, node)
