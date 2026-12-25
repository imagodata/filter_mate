# -*- coding: utf-8 -*-
"""What the first levels of the configuration tree are called, in the language of the user (audit of 23/12/2026, A8).

The file, the paths the handlers read and the search keep the keys: the tree only draws another word over them
(``JsonDelegate``), and the tooltip of the row says the key.
"""
from __future__ import annotations

from typing import Any, Dict

from qgis.PyQt.QtCore import QCoreApplication, Qt

LEVELS = 3  # the sections, their parts, and the settings of « Interface »


def _tr(text: str) -> str:
    return QCoreApplication.translate("ConfigLabels", text)


def words() -> Dict[str, str]:
    """``{what the tree holds: what it is called}``: a ``_display_name`` of config.default.json, or a key."""
    return {
        "Settings": _tr("Settings"),
        "Extensions": _tr("Extensions"),
        "AUTO_ACTIVATE": _tr("Open with the project"),
        "USER_IDENTITY": _tr("Name on the favorites"),
        "Interface": _tr("Interface"),
        "Performance": _tr("Features and performance"),  # the switches of the sections are in it too
        "FEEDBACK_LEVEL": _tr("Messages shown"),
        "LANGUAGE": _tr("Language"),
        "UI_PROFILE": _tr("Size of the panel"),
        "DOCK_POSITION": _tr("Side of the window"),
        "LAYOUT_PRESET": _tr("Layout"),
        "EXPLORING tools": _tr("Buttons of EXPLORING"),
        "Margin buttons": _tr("Buttons of the margins"),
        "Appearance": _tr("Appearance"),
        "Remote materialization": _tr("Copies of remote layers"),
        "Local copies of web services": _tr("Local copies of web services"),
        "Sources of the agent": _tr("Sources of the agent"),
        "Server filters": _tr("Filters run by the servers"),
    }


def shown(index: Any) -> str:
    """What the row of ``index`` (its key column) is called: the key it holds where it has no other name."""
    key = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
    depth, above = 1, index.parent()
    while above.isValid() and depth <= LEVELS:
        depth, above = depth + 1, above.parent()
    return words().get(key, key) if depth <= LEVELS else key


def say(model: Any, parent: Any = None, depth: int = 1) -> None:
    """What a screen reader says of the first levels of ``model``: the word drawn over the key (``shown``), not the
    key (25/12/2026). Written in the rows once they are all there: only the keys that have another word hold one."""
    known = words()
    parent = parent if parent is not None else model.invisibleRootItem()
    for row in range(parent.rowCount()):
        item = parent.child(row, 0)
        if item is None:
            continue
        said = known.get(item.text())
        said = said if said != item.text() else None
        if item.data(Qt.ItemDataRole.AccessibleTextRole) != said:  # another language: the word of the one before goes
            item.setData(said, Qt.ItemDataRole.AccessibleTextRole)
        if depth < LEVELS:
            say(model, item, depth + 1)


def key_of(index: Any) -> str:
    """The key of config.json: what a section shown under another name keeps beside it."""
    kept = index.data(Qt.ItemDataRole.UserRole)
    return kept if isinstance(kept, str) and kept else str(index.data(Qt.ItemDataRole.DisplayRole) or "")


def where(path: str) -> str:
    """« Settings > Interface > LANGUAGE » (``Setting.where``) as the tree writes it."""
    known = words()
    parts = path.split(" > ")
    return " > ".join([known.get(part, part) for part in parts[:LEVELS]] + parts[LEVELS:])
