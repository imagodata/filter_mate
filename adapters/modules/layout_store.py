"""Versioned panel placement in the QGIS project, separate from widget criteria."""
from qgis.core import QgsProject

from ...core.modules import panel_layout

SCOPE, KEY = "FilterMate", "ui_layout"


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
    if not project.writeEntry(SCOPE, KEY, panel_layout.dumps(cleaned)):
        raise panel_layout.LayoutError("The panel layout could not be saved in this project.")
    mark_dirty = getattr(project, "setDirty", None)
    if callable(mark_dirty):
        mark_dirty(True)
    return True
