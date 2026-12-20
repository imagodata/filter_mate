"""The pairs of twin panels the user keeps apart (« Keep both »), in the project: FilterMate does not offer to merge
them again (core/modules/twins.py). An entry of its own: the panels are written as before."""
from __future__ import annotations

from typing import FrozenSet, Iterable

from qgis.core import QgsProject

from ...core.modules import twins
from .layout_store import own_write

SCOPE, KEY = "FilterMate", "panel_twins_apart"


def _project(project):
    return QgsProject.instance() if project is None else project


def read_apart(project=None) -> FrozenSet[str]:
    entry = _project(project).readEntry(SCOPE, KEY, "")
    # (text, found); what a stand-in of a project answers otherwise keeps no pair
    return twins.read_apart(entry[0] if isinstance(entry, tuple) else "")


def write_apart(apart: Iterable[str], project=None) -> bool:
    """Keep ``apart`` (``twins.pair_key``) in the project; none removes the entry. Whether it changed."""
    project, apart = _project(project), frozenset(apart)
    if apart == read_apart(project):
        return False
    with own_write():
        if apart:
            return bool(project.writeEntry(SCOPE, KEY, twins.dump_apart(apart)))
        return bool(project.removeEntry(SCOPE, KEY))
