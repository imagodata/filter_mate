"""The dashboard pages kept under a name in the project (core/modules/page_state.py). An entry of its own, beside the
layout of the panels: a FilterMate that does not know it reads the panels and their layout as before, and leaves it."""
from __future__ import annotations

from typing import Any, Dict

from qgis.core import QgsProject

from ...core.modules import page_state
from .layout_store import own_write

SCOPE, KEY = "FilterMate", "panel_pages"


def _read(project):
    entry = project.readEntry(SCOPE, KEY, "")
    # (text, found); what a stand-in of a project answers otherwise keeps no page
    return page_state.read_pages(entry[0] if isinstance(entry, tuple) else "")


def read_pages(project=None) -> Dict[str, Dict[str, Any]]:
    """``{name: page}``, in the order they were kept."""
    return _read(QgsProject.instance() if project is None else project)[0]


def writable(project=None) -> bool:
    """Whether this version reads the pages of the project: not those of a newer FilterMate, which it leaves alone."""
    return _read(QgsProject.instance() if project is None else project)[1] <= page_state.VERSION


def write_pages(pages: Dict[str, Dict[str, Any]], project=None) -> bool:
    """Keep ``pages`` in the project; none removes the entry. False when it does not take them, or holds those of a
    newer FilterMate."""
    project = QgsProject.instance() if project is None else project
    kept, version = _read(project)
    if version > page_state.VERSION:
        return False
    if pages == kept and list(pages) == list(kept):
        return True
    with own_write():
        if pages:
            return bool(project.writeEntry(SCOPE, KEY, page_state.dump_pages(pages)))
        return bool(project.removeEntry(SCOPE, KEY))
