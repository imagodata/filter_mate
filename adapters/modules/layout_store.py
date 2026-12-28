"""Versioned panel placement in the QGIS project, separate from widget criteria."""
from contextlib import contextmanager

from qgis.core import QgsProject

from ...core.modules import panel_layout

SCOPE, KEY = "FilterMate", "ui_layout"
_writing = [0]


@contextmanager
def own_write():
    """While FilterMate writes its panels or their layout: the project marked modified then is its doing."""
    _writing[0] += 1
    try:
        yield
    finally:
        _writing[0] -= 1


def writing():
    """Whether the project is being marked modified by FilterMate's own entries (see ``own_write``)."""
    return _writing[0] > 0


def read(project=None):
    project = QgsProject.instance() if project is None else project
    text, _found = project.readEntry(SCOPE, KEY, "")
    return panel_layout.parse(text)


def writable(project=None):
    return read(project)[1] <= panel_layout.VERSION


def write(layout, project=None):
    project = QgsProject.instance() if project is None else project
    current, version = read(project)
    if version > panel_layout.VERSION:
        raise panel_layout.LayoutError("This project uses a newer panel layout format.")
    cleaned = panel_layout.clean(layout)
    if current == cleaned:
        return False
    with own_write():
        if not project.writeEntry(SCOPE, KEY, panel_layout.dumps(cleaned)):
            raise panel_layout.LayoutError("The panel layout could not be saved in this project.")
        mark_dirty = getattr(project, "setDirty", None)
        if callable(mark_dirty):
            mark_dirty(True)
    return True


def remove(project=None):
    """The project has no layout of its own any more: its panels are those of the profile again."""
    project = QgsProject.instance() if project is None else project
    if not project.readEntry(SCOPE, KEY, "")[0]:
        return
    with own_write():
        project.removeEntry(SCOPE, KEY)
        mark_dirty = getattr(project, "setDirty", None)
        if callable(mark_dirty):
            mark_dirty(True)
